from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models.knowledge import GraphSnapshot
from app.services.db_registry_service import DatabaseRegistryService
from app.services.graph_stream_service import GraphStreamService
from app.services.vector_store_service import VectorStoreService


@dataclass
class AppRuntimeState:
    graph_snapshot: GraphSnapshot = field(default_factory=GraphSnapshot)
    graph_stream: GraphStreamService = field(default_factory=GraphStreamService)
    vector_store: VectorStoreService = field(default_factory=VectorStoreService)
    db_registry: DatabaseRegistryService = field(default_factory=DatabaseRegistryService)
    extraction_jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    realtime_ai_prefs: dict[str, dict[str, str]] = field(default_factory=dict)
