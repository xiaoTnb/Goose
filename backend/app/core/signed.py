"""上传文件签名 URL — 给 /uploads 静态盘加一道轻量防伪门禁。

聊天图片/附件落盘后浏览器要能看（<img src> 带不了 Authorization 头），
所以不走登录票，走"签名 URL"：出库时（/history 响应、附件解析响应）由后端
签一段 `?t=<exp>.<sig>`，HMAC 密钥复用 .env 的 JWT_SECRET。
没签名/过期/篡改一律 404（不泄露文件是否存在），可枚举 URL 的老问题就此封死。

core 铁律：不 import fastapi——这里只做纯签名/校验，路由在 main.py。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_PROJECT_ROOT / ".env")

# 链接有效期与登录票对齐（7 天）：回看历史时 URL 是当场新签的，够用完一轮浏览
TTL_SECONDS = 7 * 24 * 3600


def _secret() -> bytes:
    return os.getenv("JWT_SECRET", "").encode("utf-8")


def _sig(path: str, exp: int) -> str:
    return hmac.new(_secret(), f"{exp}:{path}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def sign_url(path: str) -> str:
    """内部路径（/uploads/chat/xxx.jpg）→ 带签名参数的可访问 URL。"""
    if not path.startswith("/uploads/"):
        return path                       # 外部 URL / data URL 原样返回
    exp = int(time.time()) + TTL_SECONDS
    return f"{path}?t={exp}.{_sig(path, exp)}"


def verify(path: str, token: str) -> bool:
    """校验 `?t=` 值。密钥未配（JWT 层已拒绝启动）时一律拒绝。"""
    if not token or not _secret():
        return False
    exp_str, _, sig = token.partition(".")
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < time.time():
        return False
    return hmac.compare_digest(sig, _sig(path, exp))
