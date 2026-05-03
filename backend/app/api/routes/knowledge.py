from __future__ import annotations

import json
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.api.deps import get_runtime_state
from app.models.base import RequestEnvelope, ResponseEnvelope
from app.models.knowledge import GraphIncrementalUpdate
from app.services.knowledge_similar_service import compute_similar_neighbors
from app.services.knowledge_workspace_publish import (
    publish_database_workspace,
    workspace_subtree_ids_for_parent,
)
from app.state.runtime import AppRuntimeState

router = APIRouter(tags=["knowledge"])

# Knowledge WS（除纯文本 ping 外）客户端可发 JSON：显式请求与 REST `/api/knowledge/graph` 同构快照，便于重连后对齐。
_KNOWLEDGE_WS_RESYNC_ACTIONS = frozenset(
    {"snapshot_request", "graph_resync", "resync", "knowledge_snapshot_request"}
)


def _build_snapshot_payload(snapshot: dict) -> dict:
    return {
        "event": "snapshot_replace",
        "source": "ExtractedPageData",
        "graph_version": snapshot["graph_version"],
        "nodes": snapshot["nodes"],
        "edges": snapshot["edges"],
    }


@router.post("/api/knowledge/retrieve")
async def knowledge_retrieve(
    req: RequestEnvelope,
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    """RAG：从向量库（Chroma + 内存页）检索与用户问题相关的文本块，供助手拼接上下文。"""
    if req.action != "retrieve":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid knowledge action",
            detail={"expected_action": "retrieve"},
        )
    payload = req.payload if isinstance(req.payload, dict) else {}
    query = payload.get("query")
    if not isinstance(query, str) or not query.strip():
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.query must be a non-empty string",
        )
    retrieve_top_k_max = 32
    if "top_k" in payload and payload["top_k"] is not None:
        try:
            top_k = int(payload["top_k"])
        except (TypeError, ValueError):
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="payload.top_k must be an integer",
                detail={"reason": "not_convertible_to_int"},
            )
    else:
        top_k = 8

    if top_k < 1 or top_k > retrieve_top_k_max:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message=f"payload.top_k must be between 1 and {retrieve_top_k_max}",
            detail={"top_k": top_k, "min": 1, "max": retrieve_top_k_max},
        )
    chunks = runtime.vector_store.retrieve_chunks(query.strip(), top_k=top_k)
    return ResponseEnvelope.success(
        request_id=req.request_id,
        data={
            "query": query.strip(),
            "top_k": top_k,
            "chunk_count": len(chunks),
            "chunks": chunks,
        },
    )


@router.post("/api/knowledge/similar")
async def knowledge_similar_nodes(
    req: RequestEnvelope,
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    """点击节点：用标签/摘要构造 embedding 查询，返回余弦最相近的 chunk 及可映射的图谱节点 id。"""
    if req.action != "knowledge_similar_nodes":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid knowledge action",
            detail={"expected_action": "knowledge_similar_nodes"},
        )
    payload = req.payload if isinstance(req.payload, dict) else {}
    raw_nid = payload.get("node_id")
    node_id = str(raw_nid).strip() if raw_nid is not None else ""
    if not node_id:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.node_id is required",
        )
    top_k_max = 32
    if "top_k" in payload and payload["top_k"] is not None:
        try:
            top_k = int(payload["top_k"])
        except (TypeError, ValueError):
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="payload.top_k must be an integer",
                detail={"reason": "not_convertible_to_int"},
            )
    else:
        top_k = 12

    if top_k < 1 or top_k > top_k_max:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message=f"payload.top_k must be between 1 and {top_k_max}",
            detail={"top_k": top_k, "min": 1, "max": top_k_max},
        )

    center, neighbors = compute_similar_neighbors(runtime, node_id, top_k)
    if center is None:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="NODE_NOT_FOUND",
            message=f"Knowledge node not found: {node_id}",
            detail={"node_id": node_id},
        )

    return ResponseEnvelope.success(
        request_id=req.request_id,
        data={
            "center_node_id": node_id,
            "neighbors": neighbors,
            "top_k": top_k,
        },
    )


async def _broadcast_snapshot_replace(runtime: AppRuntimeState, request_id: str) -> None:
    """将当前内存图谱以 snapshot_replace 推给所有 Knowledge WS 订阅方。
    **`source` 与 `GET /api/knowledge/graph`、握手首包保持一致**（PM P0），避免前端多分支兼容。
    """
    increment = GraphIncrementalUpdate(
        event="snapshot_replace",
        source="ExtractedPageData",
        graph_version=runtime.graph_snapshot.graph_version,
        nodes=list(runtime.graph_snapshot.nodes),
        edges=list(runtime.graph_snapshot.edges),
    )
    await runtime.graph_stream.broadcast(
        ResponseEnvelope.success(
            request_id=request_id,
            data=increment.model_dump(by_alias=True),
        ).model_dump(by_alias=True),
    )


@router.post("/api/knowledge/workspace/publish")
async def publish_knowledge_workspace(
    req: RequestEnvelope,
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    """将指定数据库的登记目录发布为图谱「父节点 + 文档子节点」（各库独立工作区）。"""
    if req.action != "knowledge_workspace_publish":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid knowledge action",
            detail={"expected_action": "knowledge_workspace_publish"},
        )
    payload = req.payload if isinstance(req.payload, dict) else {}
    raw = payload.get("database_id")
    database_id = str(raw).strip() if raw is not None else ""
    if not database_id:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.database_id is required",
        )
    try:
        publish_database_workspace(runtime, database_id)
    except ValueError:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DATABASE_NOT_FOUND",
            message=f"Database not found: {database_id}",
            detail={"database_id": database_id},
        )
    await _broadcast_snapshot_replace(runtime, req.request_id)
    return ResponseEnvelope.success(
        request_id=req.request_id,
        data=_build_snapshot_payload(runtime.graph_snapshot.model_dump(by_alias=True)),
    )


@router.post("/api/knowledge/node/delete")
async def delete_knowledge_node(
    req: RequestEnvelope,
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    """移除指定节点及与其相连的边；删除 database 父节点时级联移除其子文档节点。"""
    if req.action != "knowledge_delete_node":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid knowledge action",
            detail={"expected_action": "knowledge_delete_node"},
        )
    payload = req.payload if isinstance(req.payload, dict) else {}
    node_id_raw = payload.get("node_id")
    node_id = str(node_id_raw).strip() if node_id_raw is not None else ""
    if not node_id:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.node_id is required",
        )
    snap = runtime.graph_snapshot
    target = next((n for n in snap.nodes if n.id == node_id), None)
    if target is None:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="NODE_NOT_FOUND",
            message=f"Knowledge node not found: {node_id}",
            detail={"node_id": node_id},
        )
    if getattr(target, "type", None) == "database":
        remove_ids = workspace_subtree_ids_for_parent(node_id, list(snap.nodes))
    else:
        remove_ids = {node_id}

    before_count = len(snap.nodes)
    snap.nodes = [n for n in snap.nodes if n.id not in remove_ids]
    if len(snap.nodes) == before_count:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="NODE_NOT_FOUND",
            message=f"Knowledge node not found: {node_id}",
            detail={"node_id": node_id},
        )
    snap.edges = [
        e for e in snap.edges if e.source not in remove_ids and e.target not in remove_ids
    ]
    runtime.graph_snapshot.graph_version += 1
    await _broadcast_snapshot_replace(runtime, req.request_id)
    return ResponseEnvelope.success(
        request_id=req.request_id,
        data=_build_snapshot_payload(runtime.graph_snapshot.model_dump(by_alias=True)),
    )


@router.get("/api/knowledge/graph")
async def get_graph(
    request_id: str = Query(default_factory=lambda: str(uuid4())),
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    try:
        snapshot = runtime.graph_snapshot.model_dump(by_alias=True)
        return ResponseEnvelope.success(
            request_id=request_id,
            data=_build_snapshot_payload(snapshot),
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="SNAPSHOT_FAILED",
            message="Failed to load knowledge graph snapshot",
            detail={"reason": str(exc)},
        )


@router.websocket("/ws/knowledge/updates")
async def knowledge_updates(ws: WebSocket) -> None:
    runtime: AppRuntimeState = ws.app.state.runtime  # type: ignore[attr-defined]
    await runtime.graph_stream.connect(ws)
    try:
        snapshot = runtime.graph_snapshot.model_dump(by_alias=True)
        await ws.send_json(
            ResponseEnvelope.success(
                request_id=str(uuid4()),
                data=_build_snapshot_payload(snapshot),
            ).model_dump(by_alias=True)
        )
        while True:
            incoming = await ws.receive_text()
            raw = incoming.strip()
            if raw.lower() == "ping":
                await ws.send_json(
                    ResponseEnvelope.success(
                        request_id=str(uuid4()),
                        data={"event": "pong", "source": "knowledge_ws"},
                    ).model_dump(by_alias=True)
                )
                continue

            if not raw.startswith("{"):
                await ws.send_json(
                    ResponseEnvelope.failure(
                        request_id=str(uuid4()),
                        code="BAD_ENVELOPE",
                        message="Knowledge WebSocket expects plain-text ping or a JSON object envelope",
                        detail={"received_prefix": raw[:120]},
                    ).model_dump(by_alias=True),
                )
                continue

            try:
                parsed: object = json.loads(raw)
            except json.JSONDecodeError as exc:
                await ws.send_json(
                    ResponseEnvelope.failure(
                        request_id=str(uuid4()),
                        code="VALIDATION_ERROR",
                        message="Invalid JSON on Knowledge WebSocket",
                        detail={"reason": str(exc)},
                    ).model_dump(by_alias=True),
                )
                continue

            if not isinstance(parsed, dict):
                await ws.send_json(
                    ResponseEnvelope.failure(
                        request_id=str(uuid4()),
                        code="BAD_ENVELOPE",
                        message="Knowledge WebSocket JSON payload must be an object",
                    ).model_dump(by_alias=True),
                )
                continue

            envelope: dict[str, object] = parsed
            try:
                req = RequestEnvelope.model_validate(envelope)
            except ValidationError as exc:
                rid = envelope.get("request_id")
                await ws.send_json(
                    ResponseEnvelope.failure(
                        request_id=str(rid).strip() if rid is not None and str(rid).strip() else str(uuid4()),
                        code="BAD_ENVELOPE",
                        message="Malformed Knowledge WebSocket request envelope",
                        detail={"errors": exc.errors()},
                    ).model_dump(by_alias=True),
                )
                continue

            if req.action not in _KNOWLEDGE_WS_RESYNC_ACTIONS:
                await ws.send_json(
                    ResponseEnvelope.failure(
                        request_id=req.request_id,
                        code="VALIDATION_ERROR",
                        message="Unknown knowledge WebSocket action",
                        detail={
                            "action": req.action,
                            "allowed_actions": sorted(_KNOWLEDGE_WS_RESYNC_ACTIONS),
                        },
                    ).model_dump(by_alias=True),
                )
                continue

            snapshot_refresh = runtime.graph_snapshot.model_dump(by_alias=True)
            await ws.send_json(
                ResponseEnvelope.success(
                    request_id=req.request_id,
                    data=_build_snapshot_payload(snapshot_refresh),
                ).model_dump(by_alias=True),
            )
    except WebSocketDisconnect:
        await runtime.graph_stream.disconnect(ws)
    except Exception:
        await runtime.graph_stream.disconnect(ws)
