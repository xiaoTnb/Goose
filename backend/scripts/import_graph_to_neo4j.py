"""把领域 YAML 种子图谱导入 Neo4j。

用法：python scripts/import_graph_to_neo4j.py --domain goose
默认替换该领域已有节点与关系，不影响其他领域数据。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

import networkx as nx
import yaml
from dotenv import load_dotenv
from neo4j import GraphDatabase

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

from app.domains.config import load_domain, resolve_domain_file  # noqa: E402

_RELATION_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _load_seed(domain: str) -> tuple[list[dict], list[dict]]:
    graph_cfg = load_domain(domain).get("retrieve", {}).get("knowledge_graph") or {}
    data_file = graph_cfg.get("data_file")
    if not data_file:
        raise RuntimeError(f"领域 {domain} 未配置 knowledge_graph.data_file")
    path = resolve_domain_file(domain, data_file)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entities = list(raw.get("entities") or [])
    relations = list(raw.get("relations") or [])
    if not entities:
        raise RuntimeError(f"图谱种子数据没有实体：{path}")
    return entities, relations


def _communities(entities: list[dict], relations: list[dict]) -> dict[str, int]:
    graph = nx.Graph()
    graph.add_nodes_from(str(entity["id"]) for entity in entities)
    graph.add_edges_from(
        (str(relation["source"]), str(relation["target"])) for relation in relations
    )
    result: dict[str, int] = {}
    for community_id, members in enumerate(
        nx.community.louvain_communities(graph, seed=42)
    ):
        for entity_id in members:
            result[entity_id] = community_id
    return result


def _replace_domain(tx, domain: str) -> None:
    tx.run("MATCH (n:Entity {domain: $domain}) DETACH DELETE n", domain=domain).consume()


def _upsert_entity(tx, domain: str, entity: dict, community_id: int | None) -> None:
    tx.run(
        """
        MERGE (n:Entity {domain: $domain, id: $id})
        SET n.name = $name,
            n.type = $type,
            n.aliases = $aliases,
            n.community_id = $community_id
        """,
        domain=domain,
        id=str(entity["id"]),
        name=str(entity["name"]),
        type=str(entity.get("type", "entity")),
        aliases=[str(alias) for alias in entity.get("aliases", [])],
        community_id=community_id,
    ).consume()


def _upsert_relation(tx, domain: str, relation: dict) -> None:
    relation_type = str(relation.get("type", "related_to")).upper()
    if not _RELATION_TYPE.fullmatch(relation_type):
        raise ValueError(f"非法关系类型：{relation_type}")
    relation_id = hashlib.sha256(
        "|".join([
            domain,
            str(relation["source"]),
            relation_type,
            str(relation["target"]),
            str(relation.get("source_document", "")),
        ]).encode("utf-8")
    ).hexdigest()
    cypher = f"""
    MATCH (source:Entity {{domain: $domain, id: $source}})
    MATCH (target:Entity {{domain: $domain, id: $target}})
    MERGE (source)-[r:{relation_type} {{id: $relation_id}}]->(target)
    SET r.domain = $domain,
        r.label = $label,
        r.evidence = $evidence,
        r.source_document = $source_document
    """
    tx.run(
        cypher,
        domain=domain,
        source=str(relation["source"]),
        target=str(relation["target"]),
        relation_id=relation_id,
        label=str(relation.get("label") or relation_type),
        evidence=str(relation.get("evidence", "")),
        source_document=str(relation.get("source_document", "")),
    ).consume()


def import_graph(domain: str) -> tuple[int, int]:
    entities, relations = _load_seed(domain)
    community_ids = _communities(entities, relations)
    uri = os.environ["NEO4J_URI"]
    user = os.environ["NEO4J_USER"]
    password = os.environ["NEO4J_PASSWORD"]
    database = os.getenv("NEO4J_DATABASE", "neo4j")

    with GraphDatabase.driver(uri, auth=(user, password)) as driver:
        driver.verify_connectivity()
        with driver.session(database=database) as session:
            session.run(
                "CREATE CONSTRAINT entity_domain_id IF NOT EXISTS "
                "FOR (n:Entity) REQUIRE (n.domain, n.id) IS UNIQUE"
            ).consume()
            session.execute_write(_replace_domain, domain)
            for entity in entities:
                session.execute_write(
                    _upsert_entity,
                    domain,
                    entity,
                    community_ids.get(str(entity["id"])),
                )
            for relation in relations:
                session.execute_write(_upsert_relation, domain, relation)
            counts = session.run(
                """
                MATCH (n:Entity {domain: $domain})
                WITH count(n) AS entities
                MATCH (:Entity {domain: $domain})-[r {domain: $domain}]->()
                RETURN entities, count(r) AS relations
                """,
                domain=domain,
            ).single(strict=True)
    return int(counts["entities"]), int(counts["relations"])


def main() -> None:
    parser = argparse.ArgumentParser(description="导入领域知识图谱到 Neo4j")
    parser.add_argument("--domain", default="goose")
    args = parser.parse_args()
    entity_count, relation_count = import_graph(args.domain)
    print(
        f"Neo4j 导入完成：domain={args.domain}, "
        f"entities={entity_count}, relations={relation_count}"
    )


if __name__ == "__main__":
    main()
