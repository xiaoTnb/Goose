"""SSE 传话筒 /api/chat/stream + 会话历史 — 归属：M5 问答线。

已接入 M3 的 ask_stream：把引擎事件迭代转成 SSE 文本流，事件按 CONTRACT §3.3 转发。
done 时把 提问 + 回答 + 来源 + 耗时持久化进 MySQL 的 messages 表；
clarify（反问）也会落库，保证多轮历史连贯。

M5+ 升级：
  POST /stream     : 支持 images（VL 转写）与 attachments（当轮附件上下文）
  POST /attachments: 聊天附件 md/txt/docx/pdf → 解析出文本（存 backend/uploads/，不入知识库不审核）
  DELETE /messages : 会话回滚（截断到 after_id），配合前端"重新生成"
  history          : 每次提问带上最近几轮，喂引擎做指代消解与生成上下文
"""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import AsyncIterator, Optional
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.core import signed
from app.core.chat_assets import purge_session_assets, uploads_path as _upload_path
from app.core.engine import ask_stream
from app.ingest import parser
from app.models.chat_asset import ChatAsset
from app.models.feedback import MessageFeedback
from app.models.common import get_db
from app.models.message import Message
from app.models.user import User

router = APIRouter(prefix="/api/chat", tags=["问答"])

_UPLOAD_DIR = Path(__file__).resolve().parents[2] / "uploads"   # backend/uploads/
_CHAT_ASSET_DIR = _UPLOAD_DIR / "chat"                          # 聊天图片落盘目录
_DATA_URL_RE = re.compile(r"^data:image/(png|jpe?g|webp|gif|bmp);base64,(.+)$", re.DOTALL)
_ALLOWED_SUFFIX = {".md", ".txt", ".docx", ".pdf"}
_MAX_FILE_BYTES = 10 * 1024 * 1024      # 10MB
_MAX_ATTACHMENT_CHARS = 8000            # 附件进上下文的字数上限（防 prompt 爆炸）
_HISTORY_TURNS = 5                      # 每次提问带几轮历史
_MAX_IMAGES = 4                         # 单轮图片上限（与前端一致）
_MAX_IMAGE_BYTES = 5 * 1024 * 1024      # 单张图片 5MB
_MAX_ATTACHMENTS = 5                    # 单轮附件上限
_MAX_VIDEOS = 1
_MAX_VIDEO_BYTES = 200 * 1024 * 1024
_ALLOWED_VIDEO_SUFFIX = {".mp4", ".webm", ".mov", ".m4v"}


class Attachment(BaseModel):
    filename: str = Field("", description="附件文件名（展示用）")
    text: str = Field("", description="附件解析出的文本（前端从 /attachments 拿到后回传）")
    url: str = Field("", description="附件落盘 URL（/uploads/xxx，历史回看/落库用）")


class VideoAttachment(BaseModel):
    filename: str = Field("", description="视频文件名")
    url: str = Field("", description="视频落盘 URL")


class ChatRequest(BaseModel):
    message: str = Field("", description="用户提问内容（纯图片提问可为空）")
    session_id: str = Field("demo-session", description="会话 ID")
    domain: str = Field("goose", description="领域名，goose / student")
    images: list[str] = Field(default_factory=list, description="图片 data URL / 公网 URL 列表")
    videos: list[VideoAttachment] = Field(default_factory=list, description="当轮视频")
    attachments: list[Attachment] = Field(default_factory=list, description="当轮附件")

    @field_validator("images")
    @classmethod
    def _check_images(cls, v: list[str]) -> list[str]:
        if len(v) > _MAX_IMAGES:
            raise ValueError(f"一次最多 {_MAX_IMAGES} 张图片")
        for u in v:
            if u.startswith("data:") and len(u) * 3 / 4 > _MAX_IMAGE_BYTES:
                raise ValueError(f"单张图片超过 {_MAX_IMAGE_BYTES // (1024 * 1024)}MB 上限")
        return v

    @field_validator("videos")
    @classmethod
    def _check_videos(cls, v: list["VideoAttachment"]) -> list["VideoAttachment"]:
        if len(v) > _MAX_VIDEOS:
            raise ValueError("一次最多上传 1 个视频")
        return v

    @field_validator("attachments")
    @classmethod
    def _check_attachments(cls, v: list["Attachment"]) -> list["Attachment"]:
        if len(v) > _MAX_ATTACHMENTS:
            raise ValueError(f"一次最多 {_MAX_ATTACHMENTS} 个附件")
        return v


def _serialize(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _save_message(db: Session, session_id: str, role: str, content: str,
                  sources: list | None = None, elapsed_ms: int | None = None,
                  msg_type: str = "chat", thinking: list | None = None,
                  selfcheck: dict | None = None,
                  domain: str | None = None, user_id: int | None = None) -> Message:
    """写一条消息到 messages 表（user 或 assistant），返回带 id 的 Message。"""
    msg = Message(
        session_id=session_id,
        user_id=user_id,
        role=role,
        domain=domain,
        msg_type=msg_type,
        content=content,
        sources=json.dumps(sources, ensure_ascii=False) if sources else None,
        thinking=json.dumps(thinking, ensure_ascii=False) if thinking else None,
        selfcheck=json.dumps(selfcheck, ensure_ascii=False) if selfcheck else None,
        elapsed_ms=elapsed_ms,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def _tag_content(message: str, images: list | None, videos: list | None,
                 attachments: list | None) -> str:
    """user 消息落库时拼多模态标记前缀：图片/附件本体不存库（太重），
    但历史回看得知道这一轮带过什么。"""
    tags: list[str] = []
    if images:
        tags.append(f"[图片×{len(images)}]")
    if videos:
        tags.append(f"[视频×{len(videos)}]")
    if attachments:
        names = "、".join(a.get("filename", "?") for a in attachments)
        tags.append(f"[附件：{names}]")
    return f"{' '.join(tags)} {message}".strip() if tags else message


def _recent_history(db: Session, session_id: str, before_id: int, turns: int = _HISTORY_TURNS) -> list[dict]:
    """按 id 倒序捞最近消息，正序拼成 [{"q":..,"a":..}] 轮次（user 后跟 assistant 才算一轮）。"""
    rows = db.execute(
        select(Message)
        .where(Message.session_id == session_id, Message.id < before_id)
        .order_by(Message.id.desc())
        .limit(turns * 2 + 2)
    ).scalars().all()
    rows = list(reversed(rows))

    pairs: list[dict] = []
    pending_q: Optional[str] = None
    for r in rows:
        if r.role == "user":
            pending_q = r.content
        elif r.role == "assistant" and pending_q is not None:
            pairs.append({"q": pending_q, "a": r.content})
            pending_q = None
    return pairs[-turns:]


def _last_was_clarify(db: Session, session_id: str, before_id: int) -> bool:
    """上一条 assistant 消息是不是 clarify 反问（配合引擎"只反问一次"防死循环）。"""
    row = db.execute(
        select(Message)
        .where(Message.session_id == session_id, Message.id < before_id, Message.role == "assistant")
        .order_by(Message.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return bool(row and row.msg_type == "clarify")


def _step(steps: list, label: str, detail: str, replace_last: bool = False) -> None:
    """把引擎事件折叠成思考步骤（落库回看 + 实时面板共用这同一份）。

    replace_last=True 表示"同一个节点的新进展"，改写上一条而不是追加
    （如联网搜索：先"正在联网搜索"，出结果后把同一条改成"找到 N 条"）。
    """
    if replace_last and steps and steps[-1]["label"] == label:
        steps[-1]["detail"] = detail
        return
    steps.append({"label": label, "detail": detail})


def _persist_assets(db: Session, message_id: int, images: list[str] | None,
                    videos: list[dict] | None, attachments: list[dict] | None) -> None:
    """多模态输入持久化：图片 dataUrl 解码存盘、附件记录 URL，关联到 user 消息。

    图片 base64 不进数据库（太重），文件落 backend/uploads/chat/，
    chat_assets 表只存关联与可访问 URL——切会话/回看历史时图片不再丢。
    URL 一律去签名存裸路径，出站时（/history）再现场签发。
    """
    assets: list[ChatAsset] = []
    for data_url in images or []:
        m = _DATA_URL_RE.match(data_url.strip())
        if not m:
            continue                        # 公网 URL / 非法格式：不落盘
        ext = "jpg" if m.group(1).startswith("jp") else m.group(1)
        name = f"{uuid4().hex[:8]}-image.{ext}"
        _CHAT_ASSET_DIR.mkdir(parents=True, exist_ok=True)
        try:
            (_CHAT_ASSET_DIR / name).write_bytes(base64.b64decode(m.group(2)))
        except Exception:
            continue                        # 解码失败别断主流程
        assets.append(ChatAsset(message_id=message_id, kind="image",
                                filename=name, url=f"/uploads/chat/{name}"))
    for a in attachments or []:
        assets.append(ChatAsset(message_id=message_id, kind="file",
                                filename=a.get("filename", ""), url=_upload_path(a.get("url") or "")))
    for video in videos or []:
        assets.append(ChatAsset(message_id=message_id, kind="video",
                                filename=video.get("filename", ""),
                                url=_upload_path(video.get("url") or "")))
    if assets:
        db.add_all(assets)
        db.commit()


def _image_to_data_url(u: str) -> str:
    """本地 /uploads/.. URL → data URL。dashscope 拉不到 localhost，
    重新生成（regenerate）时历史图片只有 URL，得读回文件转 base64 喂 VL。"""
    u = _upload_path(u)                     # 先剥签名 query（?t=...）
    if not u.startswith("/uploads/"):
        return u                            # data: 或公网 URL 原样返回
    path = _UPLOAD_DIR / u[len("/uploads/"):]
    if not path.is_file():
        return u
    ext = path.suffix.lstrip(".").lower()
    ext = {"jpg": "jpeg"}.get(ext, ext) or "jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode()
    return f"data:image/{ext};base64,{b64}"


def _video_public_url(url: str) -> str:
    path = _upload_path(url)
    if path.startswith(("https://", "http://")):
        return path
    public_base_url = _video_public_base_url()
    if not public_base_url:
        raise RuntimeError("视频分析未配置 VIDEO_PUBLIC_BASE_URL（需 OSS/CDN 等公网地址）")
    if not path.startswith("/uploads/chat/"):
        raise RuntimeError("视频分析仅支持本次聊天上传的视频")
    signed_path = signed.sign_url(path)
    path_part, separator, query = signed_path.partition("?")
    # 上传文件名允许中文；URL 出站前必须编码路径，否则 urllib/百炼会把它
    # 判为无效地址，进而报“Failed to download multimodal content”。签名查询串不编码。
    return f"{public_base_url}{quote(path_part, safe='/')}{separator}{query}"


def _video_public_base_url() -> str:
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    return os.getenv("VIDEO_PUBLIC_BASE_URL", "").strip().rstrip("/")


def _session_owner_id(db: Session, session_id: str) -> int | None | str:
    """会话归属 = 最早一条消息的 user_id（匿名会话为 None）。

    返回三态：int（归属某用户）/ None（匿名会话）/ 'missing'（会话不存在）。
    """
    row = db.execute(
        select(Message.user_id)
        .where(Message.session_id == session_id)
        .order_by(Message.id.asc())
        .limit(1)
    ).first()
    if row is None:
        return "missing"
    return row[0]


def _check_session_access(db: Session, session_id: str, user: User | None) -> None:
    """会话隔离门禁：登录者只能进自己的会话，匿名只能进匿名会话。

    - 登录：owner == me 放行（本浏览器的匿名会话登录时已被认领接口划归名下）
    - 未登录：owner 为 NULL 放行（防误看不防恶意——无认证的 ids 过滤是君子协定）
    其余一律 403。会话不存在也 403（不泄露存在性）。
    """
    owner = _session_owner_id(db, session_id)
    if owner == "missing":
        raise HTTPException(status_code=403, detail="会话不存在")
    if user is not None:
        if owner != user.id:
            raise HTTPException(status_code=403, detail="无权访问该会话")
    else:
        if owner is not None:
            raise HTTPException(status_code=403, detail="无权访问该会话")


async def _bridge(domain: str, message: str, session_id: str, db: Session,
                  images: list[str] | None = None,
                  videos: list[dict] | None = None,
                  attachments: list[dict] | None = None,
                  request: "Request | None" = None,
                  user_id: int | None = None) -> AsyncIterator[str]:
    """把 M3 ask_stream 的 dict 事件逐条转成 SSE 字符串（桥接层）。

    - 提问先落库（带图片/附件标记），再带最近几轮历史进引擎（多轮记忆/指代消解）
    - 事件流折叠成 thinking 步骤，done/clarify 时随消息落库（回看思考过程）
    - done 时把回答连同来源、耗时落库，并把两条消息 id 注入事件（前端回滚用）
    - clarify（反问）同样落库（msg_type=clarify），多轮上下文不断链
    """
    user_msg = _save_message(db, session_id, "user",
                             _tag_content(message, images, videos, attachments), domain=domain,
                             user_id=user_id)
    _persist_assets(db, user_msg.id, images, videos, attachments)
    images = [_image_to_data_url(u) for u in (images or [])]   # 历史图片 URL → base64 喂 VL
    video_urls = [_video_public_url(video.get("url") or "") for video in (videos or [])]
    history = _recent_history(db, session_id, before_id=user_msg.id)
    last_clarified = _last_was_clarify(db, session_id, before_id=user_msg.id)
    # 附件取 text；只有 url（历史消息"重新生成"重建的 payload）时从落盘文件重新解析
    atts: list[dict] = []
    for a in (attachments or []):
        if a.get("text"):
            atts.append({"filename": a["filename"], "text": a["text"]})
        elif a.get("url"):
            p = _UPLOAD_DIR / _upload_path(a["url"]).removeprefix("/uploads/")
            if p.is_file():
                try:
                    atts.append({"filename": a["filename"],
                                 "text": parser.parse_to_text(p).strip()[:_MAX_ATTACHMENT_CHARS]})
                except Exception:
                    pass                        # 解析失败：不带这个附件，别断主流程
    attachments = atts

    steps: list[dict] = []
    last_steps_sig: tuple | None = None      # 思考步骤下发去重（见循环尾部）
    async for ev in ask_stream(domain, message, session_id,
                               history=history, images=images, videos=video_urls, attachments=attachments,
                               last_clarified=last_clarified):
        # 用户已关页面/断开：停止消费事件，引擎后续节点（改写/生成）不再发起，省 token
        if request is not None and await request.is_disconnected():
            break
        # ---- 事件 → 思考步骤（实时面板与落库回看共用这一份，不让前端再自己推断） ----
        t = ev["type"]
        if t == "stage":
            # 引擎真实进入某个节点时的进度事件（看图 / 理解 / 生成 / 自评）。
            # 这些节点以前不发任何事件，前端那几秒只能挂着上一句文案，
            # 面板显示的顺序就与引擎真正的执行顺序对不上了。
            _step(steps, ev.get("label") or "处理", ev.get("detail") or "")
        elif t == "retrieve":
            q = (ev.get("queries") or [""])[0]
            oq = ev.get("original_query") or ""
            detail = f"『{q}』命中 {len(ev.get('hits') or [])} 条"
            if oq and q and oq != q:
                detail += f"（问法优化：{oq} → {q}）"
            profile = ev.get("query_profile") or {}
            extracted = []
            if profile.get("intent"):
                extracted.append(f"意图={profile['intent']}")
            if profile.get("symptoms"):
                extracted.append("症状=" + "、".join(map(str, profile["symptoms"][:4])))
            if profile.get("risk_factors"):
                extracted.append("风险=" + "、".join(map(str, profile["risk_factors"][:3])))
            if extracted:
                detail += "；Query提取：" + "，".join(extracted)
            if ev.get("attachments_used"):
                detail += "；带附件，跳过质检直接回答"
            _step(steps, "检索", detail)
        elif t == "judge":
            scores = ev.get("hit_scores") or []
            detail = (f"相关度 {ev.get('relevant')} · 覆盖度 {ev.get('coverage')} · "
                      f"{'通过' if ev.get('passed') else '未通过'}")
            if scores:
                detail += f" · 逐条相关度 {scores}"
            if ev.get("dropped"):
                detail += f" · 剔除 {ev['dropped']} 条弱块"
            if not ev.get("passed") and not ev.get("will_rewrite"):
                detail += "；不再改写，直接给结论"
            _step(steps, "判定", detail)
        elif t == "rewrite":
            _step(steps, "改述", ev.get("query") or "")
        elif t == "web_search":
            status = ev.get("status")
            if status == "searching":
                secs = int(ev.get("timeout_ms") or 0) // 1000
                _step(steps, "联网", f"知识库未命中，正在联网搜索（最多等 {secs} 秒）")
            elif status == "done":
                _step(steps, "联网",
                      f"联网搜索找到 {len(ev.get('hits') or [])} 条网络资料",
                      replace_last=True)
            elif status == "timeout":
                _step(steps, "联网", "联网搜索超时，本次未取得网络资料", replace_last=True)
            else:
                _step(steps, "联网", "联网搜索未获取到结果", replace_last=True)
        elif t == "clarify":
            _step(steps, "判定", "问题偏模糊，已向你反问")
        elif t == "selfcheck":
            if ev.get("supported") is False:
                miss = "、".join(ev.get("missing") or []) or "无明显遗漏"
                _step(steps, "自评", f"答案未经资料充分支持（置信度 {ev.get('confidence')}），"
                                   f"遗漏点：{miss}", replace_last=True)
            else:
                # 达标也要收尾，否则这一步会永远停在 stage 的"正在核查…"进行时
                _step(steps, "自评", "答案与资料一致，未发现明显遗漏", replace_last=True)

        # ---- 落库 + 转发 ----
        if t == "done":
            a_msg = _save_message(db, session_id, "assistant", ev.get("answer") or "",
                                  sources=ev.get("sources"), elapsed_ms=ev.get("elapsed_ms"),
                                  thinking=steps, selfcheck=ev.get("selfcheck") or None,
                                  domain=domain, user_id=user_id)
            ev["user_msg_id"] = user_msg.id        # 注入消息 id，前端"重新生成"用
            ev["assistant_msg_id"] = a_msg.id
            ev["session_id"] = session_id
        elif t == "clarify":
            _save_message(db, session_id, "assistant", ev.get("question") or "",
                          msg_type="clarify", thinking=steps, domain=domain, user_id=user_id)
            ev["user_msg_id"] = user_msg.id
            ev["session_id"] = session_id

        # 思考步骤快照随事件下发（仅在变化时携带——token 事件量大，没必要每帧都带）。
        # 前端据此渲染面板：实时看到的步骤 = 落库回看的步骤，两边永远同一份。
        sig = (len(steps), steps[-1]["detail"] if steps else "")
        if sig != last_steps_sig:
            ev["steps"] = [dict(s) for s in steps]
            last_steps_sig = sig
        yield _serialize(ev["type"], ev)


@router.get("/stream")
async def chat_stream_get(
    message: str = Query("", description="用户提问"),
    session_id: str = Query("demo-session", description="会话 ID"),
    domain: str = Query("goose", description="领域名"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """GET 版本（纯文字，向后兼容）：EventSource 直接调它，参数放在 URL 上。

    新前端走 POST /stream（fetch 流式），支持图片/附件且不受 URL 长度限制。
    注意 EventSource 走 SSE，DB 为同步 Session，写入量小、可接受阻塞事件循环这一小会儿。
    """
    if not message:
        raise HTTPException(status_code=422, detail="message 不能为空")
    return StreamingResponse(
        _bridge(domain, message, session_id, db),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/stream")
async def chat_stream_post(payload: ChatRequest, request: Request,
                           db: Session = Depends(get_db),
                           user: User = Depends(get_current_user)):
    """POST 版本（主力通道）：fetch + ReadableStream 消费，支持图片与附件。
    需登录才能问；消息/会话归属当前登录者（会话隔离）。"""
    if not payload.message and not payload.images and not payload.videos and not payload.attachments:
        raise HTTPException(status_code=422,
                            detail="message / images / videos / attachments 至少要有一个")
    return StreamingResponse(
        _bridge(payload.domain, payload.message, payload.session_id, db,
                images=payload.images,
                videos=[video.model_dump() for video in payload.videos],
                attachments=[a.model_dump() for a in payload.attachments],
                request=request, user_id=user.id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/history")
async def chat_history(
    session_id: str = Query("demo-session", description="会话 ID"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """按 session_id 拉取会话历史（按时间升序），供前端回看 + 多轮记忆。
    会话隔离：登录者只能回看自己名下会话，匿名只能回看匿名会话。"""
    _check_session_access(db, session_id, user)
    rows = db.execute(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(Message.id.asc())
        .limit(limit)
    ).scalars().all()

    # 批量捞这批消息的图片/附件记录（user 消息切会话回看时图片不丢）
    assets_by_msg: dict[int, list[ChatAsset]] = {}
    msg_ids = [r.id for r in rows]
    if msg_ids:
        for a in db.execute(
            select(ChatAsset).where(ChatAsset.message_id.in_(msg_ids))
        ).scalars():
            assets_by_msg.setdefault(a.message_id, []).append(a)

    result = []
    for row in rows:
        item = {
            "id": row.id,
            "role": row.role,
            "msg_type": row.msg_type or "chat",
            "content": row.content,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            # 耗时（前端在操作条右侧展示）。落库时就有，之前只是没往出带
            "elapsed_ms": row.elapsed_ms,
        }
        if row.role == "user":
            own = assets_by_msg.get(row.id) or []
            # 出站即签名：/uploads 已带验签门禁，裸路径拿不到图（防枚举）
            item["images"] = [signed.sign_url(a.url) for a in own if a.kind == "image"]
            item["videos"] = [{"filename": a.filename or "视频", "url": signed.sign_url(a.url)}
                              for a in own if a.kind == "video"]
            item["files"] = [{"filename": a.filename, "url": signed.sign_url(a.url)}
                             for a in own if a.kind == "file"]
        else:
            if row.sources:
                try:
                    item["sources"] = json.loads(row.sources)
                except json.JSONDecodeError:
                    item["sources"] = []
            if row.thinking:
                try:
                    item["thinking"] = json.loads(row.thinking)
                except json.JSONDecodeError:
                    item["thinking"] = []
            if row.selfcheck:
                try:
                    item["selfcheck"] = json.loads(row.selfcheck)
                except json.JSONDecodeError:
                    item["selfcheck"] = {}
        result.append(item)

    # 附上本人对这些回答的评价（前端据此高亮已选中的 👍/👎，避免重复评价时状态丢失）
    if msg_ids:
        fq = (select(MessageFeedback)
              .where(MessageFeedback.message_id.in_(msg_ids),
                     MessageFeedback.user_id == user.id))
        fb_map = {
            f.message_id: {"rating": f.rating, "comment": f.comment}
            for f in db.execute(fq).scalars()
        }
        for item in result:
            if item["id"] in fb_map:
                item["feedback"] = fb_map[item["id"]]
    return {"session_id": session_id, "messages": result}


@router.delete("/messages")
async def delete_messages(
    session_id: str = Query(..., description="会话 ID"),
    after_id: int = Query(0, ge=0, description="保留 id <= after_id 的消息，其后全删"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """会话回滚：截断到 after_id。前端"重新生成"= 回滚到提问前 + 重发问题。
    会话隔离：只能回滚自己有权的会话。"""
    _check_session_access(db, session_id, user)
    # 回滚区间里的图片/附件同样要先清。外键无级联，漏清必撞 1451 → 500，
    # 而前端 regenerate 遇回滚失败会直接中止，表现为"点重新生成没反应"。
    assets = purge_session_assets(db, session_id, after_id)
    result = db.execute(
        delete(Message).where(Message.session_id == session_id, Message.id > after_id)
    )
    db.commit()
    return {"session_id": session_id, "after_id": after_id, "deleted": result.rowcount,
            "deleted_assets": assets}


@router.post("/attachments")
async def upload_attachment(file: UploadFile = File(...),
                            user: User = Depends(get_current_user)):
    """聊天附件 → 文本。只做当轮上下文，不入知识库、不进审核（永久入库走 M4 上传）。

    文件落到 backend/uploads/（留档），解析复用 M2 parser（PDF 扫描页自动 OCR）。
    """
    raw = await file.read()
    if len(raw) > _MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="附件超过 10MB 上限")

    original = Path(file.filename or "attachment")
    if original.suffix.lower() not in _ALLOWED_SUFFIX:
        raise HTTPException(status_code=415, detail="只支持 md / txt / docx / pdf")

    _UPLOAD_DIR.mkdir(exist_ok=True)
    safe_name = f"{uuid4().hex[:8]}-{original.name}"
    saved = _UPLOAD_DIR / safe_name
    saved.write_bytes(raw)

    try:
        # PDF 扫描页会走视觉 OCR（慢），丢线程池别堵事件循环
        text = await run_in_threadpool(parser.parse_to_text, saved)
    except ValueError as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except ImportError as exc:
        raise HTTPException(status_code=500, detail=f"解析依赖未安装（uv sync --extra doc）：{exc}")

    text = text.strip()
    return {
        "filename": original.name,
        "chars": len(text),
        "truncated": len(text) > _MAX_ATTACHMENT_CHARS,
        "text": text[:_MAX_ATTACHMENT_CHARS],
        "url": f"/uploads/{safe_name}",   # 落盘文件的可访问 URL（前端回传 → 落 chat_assets）
    }


@router.post("/videos")
async def upload_video(file: UploadFile = File(...),
                       user: User = Depends(get_current_user)):
    if not _video_public_base_url():
        raise HTTPException(status_code=409,
                            detail="视频功能未配置 VIDEO_PUBLIC_BASE_URL（需 OSS/CDN 等公网地址）")

    original = Path(file.filename or "video")
    if original.suffix.lower() not in _ALLOWED_VIDEO_SUFFIX:
        raise HTTPException(status_code=415, detail="只支持 mp4 / webm / mov / m4v 视频")

    _CHAT_ASSET_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid4().hex[:8]}-{original.name}"
    saved = _CHAT_ASSET_DIR / safe_name
    written = 0
    try:
        with saved.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > _MAX_VIDEO_BYTES:
                    raise HTTPException(status_code=413, detail="视频超过 200MB 上限")
                target.write(chunk)
    except Exception:
        saved.unlink(missing_ok=True)
        raise

    return {
        "filename": original.name,
        "url": signed.sign_url(f"/uploads/chat/{safe_name}"),
    }
