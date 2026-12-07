"""领域配置读取 — 归属 M2。读 domains/{name}/config.yaml，驱动各领域参数。

支撑契约铁律①：领域知识只活在 domains/，core 不硬编码领域词、只读配置。
换领域(goose→student)只需改 domains/{name}/config.yaml + 放知识文件，
代码一行不用动。collection 名、chunk 阈值、检索参数全在 yaml 里。
"""
from __future__ import annotations

from pathlib import Path

import yaml

_DOMAINS_DIR = Path(__file__).resolve().parent   # backend/app/domains/


def load_domain(domain: str) -> dict:
    """读 domains/{domain}/config.yaml，返回解析后的 dict。"""
    cfg_path = _DOMAINS_DIR / domain / "config.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"没有这个领域的配置：domains/{domain}/config.yaml。"
            "新领域请在 domains/ 下新建目录 + config.yaml"
        )
    with open(cfg_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_domain_file(domain: str, relative_path: str) -> Path:
    """解析领域目录内的数据文件，并阻止 ``..`` 越出该领域目录。"""
    domain_dir = (_DOMAINS_DIR / domain).resolve()
    target = (domain_dir / relative_path).resolve()
    if target != domain_dir and domain_dir not in target.parents:
        raise ValueError(f"领域文件路径越界：{relative_path}")
    return target
