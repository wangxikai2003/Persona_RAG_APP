from app.models.knowledge import GraphIncrementalUpdate, KnowledgeEdge, KnowledgeNode


def test_graph_incremental_snapshot_payload_fields_stable() -> None:
    """PM Phase 3：`snapshot_replace` 与 REST/WS 共用同一 GraphIncrementalUpdate 外壳字段集合。"""
    node = KnowledgeNode(id="n1", label="L", type="document", summary="{}")
    upd = GraphIncrementalUpdate(
        event="snapshot_replace",
        graph_version=9,
        nodes=[node],
        edges=[],
    )
    dumped = upd.model_dump(by_alias=True)
    assert dumped["event"] == "snapshot_replace"
    assert dumped["source"] == "ExtractedPageData"
    assert dumped["graph_version"] == 9
    assert set(dumped.keys()) >= {"event", "source", "graph_version", "nodes", "edges"}


def test_graph_incremental_edge_upsert_serializes_canonical_edge_fields() -> None:
    edge = KnowledgeEdge(source="n1", target="n2", relation="related_to")
    upd = GraphIncrementalUpdate(
        event="edge_upsert",
        graph_version=3,
        nodes=[],
        edges=[edge],
    )
    dumped = upd.model_dump(by_alias=True)
    assert dumped["event"] == "edge_upsert"
    assert dumped["edges"][0]["source"] == "n1"
    assert dumped["edges"][0]["target"] == "n2"


def test_knowledge_edge_accepts_legacy_aliases() -> None:
    edge = KnowledgeEdge.model_validate({"from": "n1", "to": "n2"})
    assert edge.source == "n1"
    assert edge.target == "n2"


def test_knowledge_edge_serializes_source_target() -> None:
    edge = KnowledgeEdge.model_validate({"source": "a", "target": "b"})
    dumped = edge.model_dump(by_alias=True)

    assert dumped["source"] == "a"
    assert dumped["target"] == "b"
