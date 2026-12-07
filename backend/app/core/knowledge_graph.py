"""可迁移知识图谱检索。

领域目录中的 YAML 只是可版本化的种子数据；图计算由 ``GraphStore`` 契约
隔离。开发环境默认使用 NetworkX 有向图，生产环境可通过配置切换到 Neo4j，
上层检索器不需要改变返回结构。
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

import networkx as nx
import yaml

from app.domains.config import resolve_domain_file


@dataclass(frozen=True)
class Entity:
    id: str
    name: str
    type: str
    aliases: tuple[str, ...] = ()

    @property
    def terms(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass(frozen=True)
class Relation:
    source: str
    target: str
    type: str
    label: str
    evidence: str
    source_document: str

class GraphStore(ABC):
    """图谱后端统一契约；NetworkX 与 Neo4j 对上层暴露相同结果。"""

    @abstractmethod
    def search(self, query: str, max_hops: int = 1, top_k: int = 5) -> list[dict]:
        raise NotImplementedError

    def close(self) -> None:
        """远程后端可覆写释放连接；内存后端无需处理。"""


class NetworkXGraphStore(GraphStore):
    """NetworkX 有向多重图：实体定位、Louvain 社区和受限多跳遍历。"""

    def __init__(self, entities: Iterable[Entity], relations: Iterable[Relation],
                 community_detection: bool = True, community_seed: int = 42):
        entity_list = list(entities)
        relation_list = list(relations)
        ids = [entity.id for entity in entity_list]
        if len(ids) != len(set(ids)):
            raise ValueError("知识图谱存在重复实体 ID")

        self.entities = {entity.id: entity for entity in entity_list}
        self.relations = relation_list
        self.graph = nx.MultiDiGraph()
        for entity in entity_list:
            self.graph.add_node(entity.id, entity=entity, community=None)
        for index, relation in enumerate(relation_list):
            if relation.source not in self.entities or relation.target not in self.entities:
                raise ValueError(
                    f"知识图谱关系引用未知实体：{relation.source} -> {relation.target}"
                )
            if not relation.evidence or not relation.source_document:
                raise ValueError(
                    f"知识图谱关系缺少证据或来源：{relation.source} -> {relation.target}"
                )
            self.graph.add_edge(
                relation.source, relation.target, key=str(index), relation=relation
            )

        self.communities: dict[str, int] = {}
        if community_detection and self.graph.number_of_nodes():
            communities = nx.community.louvain_communities(
                self.graph.to_undirected(), seed=community_seed
            )
            for community_id, members in enumerate(communities):
                for entity_id in members:
                    self.communities[entity_id] = community_id
                    self.graph.nodes[entity_id]["community"] = community_id

    @classmethod
    def from_file(cls, path: str | Path, community_detection: bool = True,
                  community_seed: int = 42) -> "NetworkXGraphStore":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        entities = [
            Entity(
                id=str(item["id"]),
                name=str(item["name"]),
                type=str(item.get("type", "entity")),
                aliases=tuple(str(alias) for alias in item.get("aliases", [])),
            )
            for item in raw.get("entities", [])
        ]
        relations = [
            Relation(
                source=str(item["source"]),
                target=str(item["target"]),
                type=str(item.get("type", "related_to")),
                label=str(item.get("label") or item.get("type") or "related_to"),
                evidence=str(item.get("evidence", "")).strip(),
                source_document=str(item.get("source_document", "")).strip(),
            )
            for item in raw.get("relations", [])
        ]
        return cls(entities, relations, community_detection, community_seed)

    def matched_entities(self, query: str) -> list[tuple[Entity, float]]:
        """按名称/别名匹配查询，长词和实体名命中优先。"""
        normalized = query.casefold().replace(" ", "")
        matches: list[tuple[Entity, float]] = []
        for entity in self.entities.values():
            best = 0.0
            for term in entity.terms:
                needle = term.casefold().replace(" ", "")
                if needle and needle in normalized:
                    exact_bonus = 0.08 if term == entity.name else 0.0
                    best = max(best, min(1.0, 0.72 + exact_bonus + len(needle) * 0.02))
            if best:
                matches.append((entity, best))
        return sorted(matches, key=lambda item: (-item[1], -len(item[0].name), item[0].id))

    def neighborhood(self, root_id: str, max_hops: int) -> list[tuple[Relation, int]]:
        """按有向边向外扩展；根实体的一跳入边仅作为直接事实返回。"""
        found: list[tuple[Relation, int]] = []
        visited_relations: set[tuple[str, str, str]] = set()
        distances = nx.single_source_shortest_path_length(
            self.graph, root_id, cutoff=max_hops
        )
        for entity_id, depth in sorted(distances.items(), key=lambda item: item[1]):
            if depth >= max_hops:
                continue
            for source, target, key, data in self.graph.out_edges(
                entity_id, keys=True, data=True
            ):
                marker = (source, target, key)
                if marker not in visited_relations:
                    visited_relations.add(marker)
                    found.append((data["relation"], depth + 1))

        # 直接询问关系终点时也返回指向它的一跳事实，但不沿入边反向继续遍历。
        for source, target, key, data in self.graph.in_edges(root_id, keys=True, data=True):
            marker = (source, target, key)
            if marker not in visited_relations:
                found.append((data["relation"], 1))
        return found

    def search(self, query: str, max_hops: int = 1, top_k: int = 5) -> list[dict]:
        hits: list[dict] = []
        seen_relations: set[tuple[str, str, str, str]] = set()
        for root, entity_score in self.matched_entities(query):
            root_community = self.communities.get(root.id)
            for relation, hops in self.neighborhood(root.id, max_hops=max_hops):
                key = (
                    relation.source, relation.type, relation.target,
                    relation.source_document,
                )
                if key in seen_relations:
                    continue
                seen_relations.add(key)
                source = self.entities[relation.source]
                target = self.entities[relation.target]
                statement = f"{source.name} —{relation.label}→ {target.name}。"
                if relation.evidence:
                    statement += f"证据：{relation.evidence}"
                same_community = (
                    root_community is not None
                    and self.communities.get(relation.source) == root_community
                    and self.communities.get(relation.target) == root_community
                )
                hits.append({
                    "title": f"知识图谱：{root.name}",
                    "source": relation.source_document,
                    "text": statement,
                    "score": round(min(1.0, entity_score / hops + (0.03 if same_community else 0)), 4),
                    "channel": "graph",
                    "entity": root.name,
                    "hops": hops,
                    "community": root_community,
                })
        return sorted(hits, key=lambda hit: (-hit["score"], hit["text"]))[:top_k]


# 兼容既有调用和测试名称；实际实现已经是 NetworkX 图计算后端。
GraphIndex = NetworkXGraphStore


class Neo4jGraphStore(GraphStore):
    """Neo4j 生产适配器；仅在 provider=neo4j 时加载官方驱动。"""

    def __init__(self, uri: str, user: str, password: str, domain: str,
                 database: str = "neo4j"):
        from neo4j import GraphDatabase

        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.domain = domain
        self.database = database

    @classmethod
    def from_config(cls, config: dict, domain: str) -> "Neo4jGraphStore":
        def required_env(name_key: str, default_name: str) -> str:
            env_name = str(config.get(name_key, default_name))
            value = os.getenv(env_name)
            if not value:
                raise RuntimeError(f"Neo4j 配置缺少环境变量：{env_name}")
            return value

        return cls(
            required_env("uri_env", "NEO4J_URI"),
            required_env("user_env", "NEO4J_USER"),
            required_env("password_env", "NEO4J_PASSWORD"),
            domain,
            str(config.get("database", "neo4j")),
        )

    def search(self, query: str, max_hops: int = 1, top_k: int = 5) -> list[dict]:
        hops = max(1, min(int(max_hops), 5))
        cypher = f"""
        MATCH (root)
        WHERE root.domain = $domain
          AND any(term IN [root.name] + coalesce(root.aliases, [])
                  WHERE toLower(replace($query, ' ', '')) CONTAINS
                        toLower(replace(term, ' ', '')))
        CALL (root) {{
          MATCH p=(root)-[*1..{hops}]->()
          UNWIND relationships(p) AS rel
          RETURN rel, min(length(p)) AS hops
          UNION
          MATCH ()-[rel]->(root)
          RETURN rel, 1 AS hops
        }}
        RETURN root.name AS entity,
               startNode(rel).name AS source_name,
               endNode(rel).name AS target_name,
               coalesce(rel.label, type(rel)) AS label,
               coalesce(rel.evidence, '') AS evidence,
               coalesce(rel.source_document, '') AS source_document,
               hops
        ORDER BY hops ASC
        LIMIT $top_k
        """
        with self.driver.session(database=self.database) as session:
            records = list(session.run(
                cypher,
                {"query": query, "top_k": top_k, "domain": self.domain},
            ))
        return [
            {
                "title": f"知识图谱：{record['entity']}",
                "source": record["source_document"],
                "text": (
                    f"{record['source_name']} —{record['label']}→ {record['target_name']}。"
                    f"证据：{record['evidence']}"
                ),
                "score": round(1.0 / int(record["hops"]), 4),
                "channel": "graph",
                "entity": record["entity"],
                "hops": int(record["hops"]),
            }
            for record in records
        ]

    def close(self) -> None:
        self.driver.close()


@lru_cache(maxsize=8)
def _networkx_store(path: str, mtime_ns: int, community_detection: bool,
                    community_seed: int) -> NetworkXGraphStore:
    del mtime_ns  # 只用于文件变更时生成新的缓存键
    return NetworkXGraphStore.from_file(path, community_detection, community_seed)


def _build_store(domain: str, graph_cfg: dict) -> GraphStore:
    provider = str(graph_cfg.get("provider", "networkx")).lower()
    if provider == "neo4j":
        return Neo4jGraphStore.from_config(graph_cfg.get("neo4j") or {}, domain)
    if provider != "networkx":
        raise ValueError(f"不支持的知识图谱 provider：{provider}")

    relative_path = graph_cfg.get("data_file")
    if not relative_path:
        raise ValueError("NetworkX 知识图谱未配置 data_file")
    path = resolve_domain_file(domain, relative_path)
    if not path.exists():
        raise FileNotFoundError(f"知识图谱种子数据不存在：{path}")
    community_cfg = graph_cfg.get("community") or {}
    return _networkx_store(
        str(path), path.stat().st_mtime_ns,
        bool(community_cfg.get("enable", True)),
        int(community_cfg.get("seed", 42)),
    )


def search_graph(query: str, domain: str, top_k: int = 5) -> list[dict]:
    """按配置选择图后端；图谱不可用时安全退化到其他检索通道。"""
    from app.domains.config import load_domain

    cfg = load_domain(domain)
    graph_cfg = cfg.get("retrieve", {}).get("knowledge_graph") or {}
    if not graph_cfg.get("enable"):
        return []
    store: GraphStore | None = None
    try:
        store = _build_store(domain, graph_cfg)
        return store.search(
            query,
            max_hops=max(1, int(graph_cfg.get("max_hops", 1))),
            top_k=min(top_k, max(1, int(graph_cfg.get("max_hits", top_k)))),
        )
    except Exception as exc:
        print(f"[warn] 知识图谱检索失败，退回向量/BM25：{exc}")
        return []
    finally:
        if store is not None:
            store.close()
