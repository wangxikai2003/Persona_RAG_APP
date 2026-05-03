"""点击图谱节点时：用节点摘要/标签构造查询，量纲检索最相近 chunk，并尽量映射回图谱节点 id。"""

from __future__ import annotations

from typing import Any

from app.models.knowledge import KnowledgeNode
from app.state.runtime import AppRuntimeState


def build_similarity_query(node: KnowledgeNode) -> str:
    parts: list[str] = []
    if node.label:
        parts.append(node.label.strip())
    if node.summary:
        parts.append(node.summary.strip())
    if node.source_ref:
        parts.append(str(node.source_ref).strip())
    return "\n".join(p for p in parts if p).strip()


def _source_file_from_chunk(chunk: dict[str, Any]) -> str:
    meta = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
    sf = meta.get("source_file")
    if sf is not None and str(sf).strip():
        return str(sf).strip()
    cid = str(chunk.get("chunk_id") or "")
    if ":" in cid:
        return cid.split(":")[0].strip()
    return ""


def _similarity_score(chunk: dict[str, Any]) -> float:
    """Chroma cosine：distance ≈ 1 - cosine_similarity，故 similarity = 1 - distance。"""
    dist = chunk.get("distance")
    if dist is not None:
        try:
            d = float(dist)
            return max(0.0, min(1.0, 1.0 - d))
        except (TypeError, ValueError):
            pass
    rel = chunk.get("relevance")
    if rel is not None:
        try:
            return max(0.0, min(1.0, float(rel)))
        except (TypeError, ValueError):
            pass
    return 0.0


def resolve_optional_graph_node_id(nodes: list[KnowledgeNode], chunk: dict[str, Any]) -> str | None:
    """用 chunk 的 source_file / chunk_id 前缀匹配登记文档或抽取行节点。"""
    sf = _source_file_from_chunk(chunk)
    if not sf:
        return None
    for n in nodes:
        ref = (n.source_ref or "").strip()
        md = n.metadata if isinstance(n.metadata, dict) else {}
        if ref == sf or md.get("source_file") == sf:
            return n.id
        if n.type == "document" and (n.label or "").strip() == sf:
            return n.id
    return None


def _neighbor_label(chunk: dict[str, Any]) -> str:
    sf = _source_file_from_chunk(chunk) or "chunk"
    raw = str(chunk.get("content") or "")
    head = raw.replace("\n", " ").strip()[:88]
    if len(raw) > 88:
        head = f"{head}…"
    return f"{sf} · {head}" if head else sf


def compute_similar_neighbors(
    runtime: AppRuntimeState,
    center_node_id: str,
    top_k: int,
) -> tuple[KnowledgeNode | None, list[dict[str, Any]]]:
    snap = runtime.graph_snapshot
    center = next((n for n in snap.nodes if n.id == center_node_id), None)
    if center is None:
        return None, []

    q = build_similarity_query(center)
    if not q:
        q = center.label or center_node_id

    k = max(1, min(int(top_k), 32))
    chunks = runtime.vector_store.retrieve_chunks(q, top_k=k)

    seen_chunk_ids: set[str] = set()
    neighbors: list[dict[str, Any]] = []
    for ch in chunks:
        cid = str(ch.get("chunk_id") or "")
        if not cid or cid in seen_chunk_ids:
            continue
        seen_chunk_ids.add(cid)
        sim = _similarity_score(ch)
        gid = resolve_optional_graph_node_id(list(snap.nodes), ch)
        meta = ch.get("metadata") if isinstance(ch.get("metadata"), dict) else {}
        neighbors.append(
            {
                "chunk_id": cid,
                "label": _neighbor_label(ch),
                "similarity": round(float(sim), 6),
                "optional_graph_node_id": gid,
            }
        )

    neighbors.sort(key=lambda x: (-float(x["similarity"]), x["chunk_id"]))
    return center, neighbors
