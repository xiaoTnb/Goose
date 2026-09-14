"""M2 验收脚本 — 你自己跑、自己看断言，不依赖我下结论。

用法：
    cd backend
    uv run python tests/acceptance.py

全程用真实 embedding（消耗你 DashScope 额度 2 次），
每步打印 ✓/✗ 和『实际 vs 预期』，任何一步 ✗ 会非零退出。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 让脚本从任何 cwd 都能 import app
_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(_BACKEND.parent / ".env")

from app.core.retrievers import retrieve  # noqa: E402
from app.ingest.chunker import chunk_text  # noqa: E402
from app.ingest.parser import parse_to_text  # noqa: E402
from app.ingest.pipeline import (  # noqa: E402
    _client,
    _collection,
    ingest_document,
    review_document,
)

SRC = _BACKEND / "app" / "domains" / "goose" / "knowledge" / "goose_knowledge.md"
_failures = 0


def check(name: str, actual, expected):
    global _failures
    ok = actual == expected if not isinstance(expected, (set,)) else actual == expected
    mark = "✓" if ok else "✗"
    print(f"  {mark} {name}：实际={actual!r} 预期={expected!r}")
    if not ok:
        _failures += 1


def require(cond: bool, name: str, actual, expected):
    """用于『包含 / 非空』这类 isn't 精确等值判断。"""
    global _failures
    ok = bool(cond)
    print(f"  {'✓' if ok else '✗'} {name}：实际={actual!r} 应满足 {expected}")
    if not ok:
        _failures += 1


print("== [0] 清场 ==")
client = _client()
try:
    client.delete_collection("goose_kb")  # 从空库开始，杜绝残留干扰
except Exception:
    pass  # 集合不存在也一样是"空场"，幂等可重跑
col = _collection("goose", client)
check("[0] 起点块数", col.count(), 0)

print("\n== [1] 解析 ==")
text = parse_to_text(SRC)
require(text.strip(), "[1] 解析出非空文本", f"{len(text)} 字", "非空")

print("\n== [2] 分块 ==")
chunks = chunk_text(text)
check("[2] 块数", len(chunks), 3)
require(any(c["title"].find("饲养") >= 0 for c in chunks), "[2] 含『鹅的饲养』", chunks, "含饲养块")

print("\n== [3] 入库(真实向量化) ==")
r = ingest_document(SRC)
check("[3] ingest 的 chunks", r["chunks"], 3)
check("[3] 库块数", col.count(), 3)

print("\n== [4] 门禁：pending 应检索不到 ==")
q = "鹅平时喜欢吃什么食物？"
check("[4] 未审核命中", len(retrieve(q)), 0)

print("\n== [5] 审核通过后可检索 ==")
review_document(r["doc_id"], "approved")
hits = retrieve(q, top_k=3)
check("[5] 审核后命中", len(hits), 3)
require(hits and hits[0]["title"].find("饲养") >= 0, "[5] 最相关是『饲养』块", hits[0] if hits else None, "饲养")

print("\n== [6] 块 metadata 字段齐全 ==")
m = col.get(include=["metadatas"])["metadatas"][0]
for key in ("title", "doc_id", "source", "ocr_used", "status", "created_at"):
    require(key in m, f"[6] 含字段 {key}", m.get(key), "存在")

print("\n" + ("═" * 40))
if _failures == 0:
    print("全部 ✓  — M2 验收通过，可上 git。")
else:
    print(f"有 {_failures} 处 ✗，请根据『实际 vs 预期』排查。")
    sys.exit(1)