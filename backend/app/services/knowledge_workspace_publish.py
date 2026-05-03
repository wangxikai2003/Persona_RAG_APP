"""将单个 Structured Data 数据库（独立 RAG 工作区）发布为知识图谱中的父节点及其文档子节点。"""

from __future__ import annotations

from app.models.knowledge import KnowledgeEdge, KnowledgeNode
from app.state.runtime import AppRuntimeState


def workspace_parent_node_id(database_id: str) -> str:
    return f"db-workspace-{database_id}"


def workspace_document_node_id(database_id: str, document_id: str) -> str:
    return f"{workspace_parent_node_id(database_id)}-doc-{document_id}"


def _utc_now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def publish_database_workspace(runtime: AppRuntimeState, database_id: str) -> None:
    """用目录登记数据替换该库在图谱中的工作区子树，并 bump graph_version。"""
    meta = runtime.db_registry.get_database(database_id)
    if meta is None:
        raise ValueError("DATABASE_NOT_FOUND")  # noqa: TRY003

    snap = runtime.graph_snapshot
    parent_id = workspace_parent_node_id(database_id)
    doc_prefix = parent_id + "-doc-"

    removed = {
        n.id
        for n in snap.nodes
        if n.id == parent_id or n.id.startswith(doc_prefix)
    }
    snap.nodes = [n for n in snap.nodes if n.id not in removed]
    snap.edges = [
        e for e in snap.edges if e.source not in removed and e.target not in removed
    ]

    summary_bits = [
        meta.description.strip(),
        f"{meta.document_count} 个登记数据源",
        meta.embedding_model,
    ]
    parent = KnowledgeNode(
        id=parent_id,
        label=meta.name,
        type="database",
        summary=" · ".join(x for x in summary_bits if x),
        source_ref=database_id,
        x=40.0,
        y=40.0,
        z=24.0,
        metadata={
            "workspace_database_id": database_id,
            "role": "rag_agent_workspace",
            "pdf_parse_mode": meta.pdf_parse_mode,
            "chunk_size": meta.chunk_size,
            "chunk_overlap": meta.chunk_overlap,
            "sql_tables": meta.sql_tables,
            "last_extract_at": meta.last_extract_at,
            "published_at": _utc_now_iso(),
        },
    )
    snap.nodes.append(parent)

    for index, doc in enumerate(meta.documents):
        cid = workspace_document_node_id(database_id, doc.document_id)
        child = KnowledgeNode(
            id=cid,
            label=doc.file_name,
            type="document",
            summary=f"{doc.status} · {doc.page_count} pages · {doc.row_count} rows · {doc.doc_kind}",
            source_ref=doc.file_name,
            x=55.0 + float((index % 9) * 9),
            y=35.0 + float((index % 6) * 7),
            z=18.0 + float((index % 4) * 3),
            metadata={
                "workspace_database_id": database_id,
                "document_id": doc.document_id,
                "doc_kind": doc.doc_kind,
                "sql_table_ref": doc.sql_table_ref or "",
                "parent_workspace_node_id": parent_id,
            },
        )
        snap.nodes.append(child)
        snap.edges.append(
            KnowledgeEdge(
                source=parent_id,
                target=cid,
                relation="contains",
                metadata={"workspace_database_id": database_id},
            )
        )

    snap.graph_version += 1


def workspace_subtree_ids_for_parent(parent_node_id: str, snapshot_nodes: list[KnowledgeNode]) -> set[str]:
    """父节点 id 及所有 `…-doc-…` 子节点。"""
    ids = {parent_node_id}
    prefix = parent_node_id + "-doc-"
    for n in snapshot_nodes:
        if n.id.startswith(prefix):
            ids.add(n.id)
    return ids
