from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


NodeType = Literal["meeting", "document", "insight", "entity", "database"]
GraphEvent = Literal["node_upsert", "edge_upsert", "snapshot_replace"]


class KnowledgeNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    type: NodeType
    summary: str = ""
    source_ref: Optional[str] = None
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=_utc_now_iso)


class KnowledgeEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: str = Field(
        validation_alias=AliasChoices("source", "from", "from_node"),
        serialization_alias="source",
    )
    target: str = Field(
        validation_alias=AliasChoices("target", "to", "to_node"),
        serialization_alias="target",
    )
    relation: str = "related_to"
    weight: float = Field(default=1.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_version: int = Field(default=0, ge=0)
    nodes: list[KnowledgeNode] = Field(default_factory=list)
    edges: list[KnowledgeEdge] = Field(default_factory=list)


class GraphIncrementalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: GraphEvent
    source: str = "ExtractedPageData"
    graph_version: int = Field(default=0, ge=0)
    nodes: list[KnowledgeNode] = Field(default_factory=list)
    edges: list[KnowledgeEdge] = Field(default_factory=list)
