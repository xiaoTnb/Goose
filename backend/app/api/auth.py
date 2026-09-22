"""注册 / 登录 / me / 用户管理 — 归属：M6 认证（管理线）。

免登录对话：问答不设门槛；本模块只服务"知识库管理 / 数据看板"的管理入口。
- 开放注册，首个注册用户自动 admin（初始化管理员），其余 user
- 密码 bcrypt（原生 API）；JWT HS256 七天，密钥读根目录 .env 的 JWT_SECRET
- 登录限速：同 用户名+IP 连续失败 5 次锁 15 分钟（内存级，单机够用）
- 修改密码：本人凭旧密码改；admin 可重置任何人密码
- 用户管理：admin 可列用户 / 改角色 / 启用禁用（防最后一个 admin 被降级或禁用自锁）
- 禁用：登录拦截 + get_current_user 拦截（已发出的票立即失效，不用等 7 天）

依赖注入：get_current_user / require_admin 供 documents / admin 等 admin 接口复用。
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.common import get_db
from app.models.user import User

# auth.py → app → backend → 仓库根，读根 .env（与其他模块一致，自包含不依赖 import 顺序）
load_dotenv(Path(__file__).resolve().parents[3] / ".env")

router = APIRouter(prefix="/api/auth", tags=["认证"])

# 登录限速：键 = "用户名|客户端IP"，值 = [连续失败次数, 锁到时间戳(0=未锁)]
# 内存级实现，重启清零——单机校园部署可接受；多实例部署时再挪 Redis
_MAX_FAILS = 5
_LOCK_SECONDS = 15 * 60
_login_fails: dict[str, list] = {}

# 用户名白名单：字母 / 数字 / 下划线 / 汉字（防怪符号注册污染展示层）
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]+$")


def _check_rate_limit(username: str, request: Request) -> None:
    """连续失败达阈值后锁定，锁定期内直接 429，不碰 bcrypt（防暴力破解）。"""
    key = f"{username}|{request.client.host if request.client else '?'}"
    fails, locked_until = _login_fails.get(key, [0, 0])
    if locked_until and time.time() < locked_until:
        remain = int((locked_until - time.time()) / 60) + 1
        raise HTTPException(status_code=429, detail=f"失败次数过多，请约 {remain} 分钟后再试")


def _record_login_fail(username: str, request: Request) -> None:
    key = f"{username}|{request.client.host if request.client else '?'}"
    fails, locked_until = _login_fails.get(key, [0, 0])
    fails += 1
    if fails >= _MAX_FAILS:
        _login_fails[key] = [fails, time.time() + _LOCK_SECONDS]
    else:
        _login_fails[key] = [fails, 0]


def _clear_login_fails(username: str, request: Request) -> None:
    """登录成功即清零（避免历史失败长期累积误锁）。"""
    key = f"{username}|{request.client.host if request.client else '?'}"
    _login_fails.pop(key, None)

# 密码哈希：bcrypt 原生 API（passlib 1.7 与 bcrypt 5.0 不兼容，弃用）
# bcrypt 只取前 72 字节，超长密码截断（UTF-8 中文一字 3 字节，64 字符也可能超）


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("ascii")


def _verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], hashed.encode("ascii"))
    except ValueError:  # 哈希串损坏等异常一律视为不匹配
        return False

# JWT：HS256 对称签名，密钥只从根目录 .env 的 JWT_SECRET 读。
# 缺失直接拒绝启动——带着默认密钥部署 = 任何人都能伪造管理员票，比起不来严重得多。
_JWT_SECRET = os.getenv("JWT_SECRET", "")
if not _JWT_SECRET:
    raise RuntimeError(
        "缺少 JWT_SECRET：请在项目根 .env 写入 JWT_SECRET=<长随机串> 后重启"
        "（生成示例：python -c \"import secrets;print(secrets.token_hex(32))\"）"
    )
_JWT_ALGO = "HS256"
_TOKEN_DAYS = int(os.getenv("JWT_TOKEN_DAYS", "7"))


class RegisterBody(BaseModel):
    username: str = Field(..., min_length=3, max_length=32, description="用户名")
    password: str = Field(..., min_length=6, max_length=64, description="密码")


class ChangePasswordBody(BaseModel):
    old_password: str = Field(..., description="旧密码")
    new_password: str = Field(..., min_length=6, max_length=64, description="新密码")


class ResetPasswordBody(BaseModel):
    new_password: str = Field(..., min_length=6, max_length=64, description="新密码")


class RoleBody(BaseModel):
    role: str = Field(..., pattern="^(user|admin)$", description="目标角色")


class ActiveBody(BaseModel):
    is_active: bool = Field(..., description="true 启用 / false 禁用")


class LoginBody(BaseModel):
    username: str
    password: str


def _make_token(user: User) -> str:
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "exp": datetime.now(timezone.utc) + timedelta(days=_TOKEN_DAYS),
    }
    return jwt.encode(payload, _JWT_SECRET, algorithm=_JWT_ALGO)


def _user_out(user: User) -> dict:
    return {
        "id": user.id, "username": user.username, "role": user.role,
        "is_active": bool(user.is_active),
    }


@router.post("/register")
async def register(body: RegisterBody, db: Session = Depends(get_db)):
    """开放注册。首个注册用户自动 admin（初始化管理员），其余都是 user。"""
    if not _USERNAME_RE.fullmatch(body.username):
        raise HTTPException(status_code=422, detail="用户名只能包含中文、字母、数字、下划线")
    exists = db.execute(select(User).where(User.username == body.username)).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="用户名已被注册")
    count = db.execute(select(func.count(User.id))).scalar() or 0
    user = User(
        username=body.username,
        password_hash=_hash_password(body.password),
        role="admin" if count == 0 else "user",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": _make_token(user), "user": _user_out(user)}


@router.post("/login")
async def login(body: LoginBody, request: Request, db: Session = Depends(get_db)):
    """校验密码 → 发 7 天 JWT。连续失败 5 次锁定 15 分钟（防暴力破解）。"""
    _check_rate_limit(body.username, request)
    user = db.execute(select(User).where(User.username == body.username)).scalar_one_or_none()
    if not user or not _verify_password(body.password, user.password_hash):
        _record_login_fail(body.username, request)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    # 密码对了但账号被禁用 → 403（不记失败次数，这不是爆破）
    if not user.is_active:
        raise HTTPException(status_code=403, detail="该账号已被禁用，请联系管理员")
    _clear_login_fails(body.username, request)
    return {"token": _make_token(user), "user": _user_out(user)}


# ---- 依赖注入：admin 接口的守门人（documents / admin 路由 Depends 复用） ----

def get_current_user(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    """解析 Authorization: Bearer <jwt> → 查库拿用户。无效/过期一律 401。"""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="未登录")
    try:
        payload = jwt.decode(authorization[7:], _JWT_SECRET, algorithms=[_JWT_ALGO])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    user = db.get(User, int(payload.get("sub", 0)))
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    # 禁用立即生效：票还在 7 天有效期内也拦下（不用等自然过期）
    if not user.is_active:
        raise HTTPException(status_code=403, detail="该账号已被禁用，请联系管理员")
    return user


def get_current_user_optional(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User | None:
    """可选登录：有有效 token → 返回用户；无/无效 → 返回 None（不抛 401）。

    问答线免登录定位用：匿名照常对话，登录者消息会话归属自己。
    """
    if not authorization.startswith("Bearer "):
        return None
    try:
        payload = jwt.decode(authorization[7:], _JWT_SECRET, algorithms=[_JWT_ALGO])
    except jwt.PyJWTError:
        return None
    user = db.get(User, int(payload.get("sub", 0)))
    if user is not None and not user.is_active:
        return None          # 被禁用者按匿名处理：能问，但消息不再归属该账号
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """管理接口守门：登录且 role=admin 才放行。"""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    """前端刷新页面后校验 localStorage 里的票还有没有效。"""
    return {"user": _user_out(user)}


@router.post("/change-password")
async def change_password(body: ChangePasswordBody, user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """本人凭旧密码改新密码。改完旧票 7 天内仍有效（无吊销机制，接受此取舍）。"""
    if not _verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=401, detail="旧密码不正确")
    user.password_hash = _hash_password(body.new_password)
    db.add(user)
    db.commit()
    return {"ok": True}


# ---- 用户管理（admin）：列表 / 改角色 / 重置密码 ----

@router.get("/users")
async def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    users = db.execute(select(User).order_by(User.id.asc())).scalars().all()
    return {"users": [{**_user_out(u), "created_at": u.created_at.isoformat()} for u in users]}


@router.put("/users/{user_id}/role")
async def set_role(user_id: int, body: RoleBody, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    """改角色。防线：不允许把最后一个 admin 降级（否则系统再无人能进管理面）。"""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if target.role == "admin" and body.role == "user":
        admin_count = db.execute(
            select(func.count(User.id)).where(User.role == "admin")
        ).scalar() or 0
        if admin_count <= 1:
            raise HTTPException(status_code=400, detail="系统至少保留一名管理员，无法降级")
    target.role = body.role
    db.add(target)
    db.commit()
    return {"ok": True, "user": _user_out(target)}


@router.put("/users/{user_id}/password")
async def reset_password(user_id: int, body: ResetPasswordBody,
                         admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """admin 重置任意用户密码（用户忘记密码时的兜底通道）。"""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    target.password_hash = _hash_password(body.new_password)
    db.add(target)
    db.commit()
    return {"ok": True}


@router.put("/users/{user_id}/status")
async def set_user_status(user_id: int, body: ActiveBody,
                          admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """启用 / 禁用账号。禁用立即生效：登录被拦 + 已发出的票在 get_current_user 处一并拦。

    两道自锁防线（与降级同思路）：
      ① 不能禁用自己 —— 否则点一下就登不出去也进不来；
      ② 不能禁用最后一名启用状态的管理员 —— 否则管理面无人可进。
    """
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if not body.is_active:
        if target.id == admin.id:
            raise HTTPException(status_code=400, detail="不能禁用当前登录的自己")
        if target.role == "admin":
            active_admins = db.execute(
                select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))
            ).scalar() or 0
            if active_admins <= 1:
                raise HTTPException(status_code=400, detail="系统至少保留一名启用的管理员，无法禁用")
    target.is_active = body.is_active
    db.add(target)
    db.commit()
    db.refresh(target)
    return {"ok": True, "user": _user_out(target)}
