from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.settings import settings
from app.models.maidx import ExtractedPageData
from app.services.embedding_service import EmbeddingService

try:
    import chromadb
except Exception:  # pragma: no cover
    chromadb = None


def _chroma_safe_metadata(md: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Chroma 要求 metadata 值为 str / int / float / bool；复杂结构转成字符串以免整批 upsert 失败。"""
    if not md:
        return {}
    out: dict[str, Any] = {}
    for key, raw in md.items():
        sk = str(key)
        if raw is None:
            continue
        if isinstance(raw, (str, int, float, bool)):
            out[sk] = raw if not isinstance(raw, str) else raw[:20000]
        else:
            out[sk] = str(raw)[:20000]
    return out


@dataclass
class VectorStoreService:
    """Vector store adapter with ChromaDB + memory fallback."""

    extracted_pages: list[ExtractedPageData] = field(default_factory=list)
    _embedding_service: EmbeddingService = field(default_factory=EmbeddingService)
    _collection: Optional[object] = None

    def __post_init__(self) -> None:
        if chromadb is None:
            return
        try:
            client = chromadb.PersistentClient(path=settings.chroma_path)
            self._collection = client.get_or_create_collection(
                name="extracted_page_data",
                metadata={"hnsw:space": "cosine"},
            )
        except Exception:
            self._collection = None

    def add_extracted_pages(self, pages: list[ExtractedPageData]) -> int:
        self.extracted_pages.extend(pages)
        if self._collection is not None and pages:
            texts = [item.content for item in pages]
            embeddings = self._embedding_service.embed_texts(texts)
            ids = [f"{item.source_file}:{item.page_number}:{item.chunk_index}" for item in pages]
            metadatas = [_chroma_safe_metadata(item.metadata) for item in pages]
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=texts,
                metadatas=metadatas,
            )
        return len(pages)

    def retrieve_chunks(self, query: str, top_k: int = 8) -> list[dict[str, Any]]:
        """Hybrid RAG retrieval: Chroma cosine query when available, else lexical overlap on ram pages."""
        text = query.strip()
        if not text:
            return []
        k = max(1, min(int(top_k), 32))
        # Chroma 为持久化库：重启后 extracted_pages 可能为空但集合仍有向量，必须用 Chroma 查。
        if self._collection is not None:
            try:
                coll_count = int(self._collection.count())
                if coll_count <= 0:
                    return self._lexical_chunks(text, k)
                emb_batch = self._embedding_service.embed_texts([text])
                if not emb_batch:
                    return self._lexical_chunks(text, k)
                n_results = min(k, coll_count)
                raw = self._collection.query(
                    query_embeddings=[emb_batch[0]],
                    n_results=n_results,
                    include=["documents", "metadatas", "distances"],
                )
                out: list[dict[str, Any]] = []
                ids_list = raw.get("ids") or [[]]
                docs_list = raw.get("documents") or [[]]
                meta_list = raw.get("metadatas") or [[]]
                dist_list = raw.get("distances") or [[]]
                row_ids = ids_list[0] if ids_list else []
                row_docs = docs_list[0] if docs_list else []
                row_meta = meta_list[0] if meta_list else []
                row_dist = dist_list[0] if dist_list else []
                for i, cid in enumerate(row_ids):
                    doc = row_docs[i] if i < len(row_docs) else ""
                    meta = row_meta[i] if i < len(row_meta) else {}
                    dist = float(row_dist[i]) if i < len(row_dist) else 0.0
                    relevance = max(0.0, min(1.0, 1.0 - dist))
                    out.append(
                        {
                            "chunk_id": str(cid),
                            "content": str(doc or ""),
                            "metadata": dict(meta) if isinstance(meta, dict) else {},
                            "distance": dist,
                            "relevance": relevance,
                            "method": "chroma",
                        }
                    )
                return out
            except Exception:
                return self._lexical_chunks(text, k)
        return self._lexical_chunks(text, k)

    def _lexical_chunks(self, query: str, top_k: int) -> list[dict[str, Any]]:
        tokens = {t for t in re.findall(r"[^\W_]+", query.lower(), flags=re.UNICODE) if len(t) > 1}
        if not tokens:
            tokens = {query.lower().strip()}
        scored: list[tuple[float, ExtractedPageData, str]] = []
        for page in self.extracted_pages:
            blob = f"{page.source_file}\n{page.content}".lower()
            hits = sum(1 for t in tokens if t in blob)
            score = hits / max(len(tokens), 1)
            cid = f"{page.source_file}:{page.page_number}:{page.chunk_index}"
            scored.append((score, page, cid))
        scored.sort(key=lambda x: (-x[0], -len(x[1].content)))
        top = [x for x in scored if x[0] > 0][:top_k]
        if not top and self.extracted_pages:
            tail = self.extracted_pages[-top_k:]
            return [
                {
                    "chunk_id": f"{p.source_file}:{p.page_number}:{p.chunk_index}",
                    "content": p.content,
                    "metadata": dict(p.metadata) if p.metadata else {},
                    "distance": None,
                    "relevance": 0.15,
                    "method": "lexical_fallback_recent",
                }
                for p in tail
            ]
        return [
            {
                "chunk_id": cid,
                "content": page.content,
                "metadata": dict(page.metadata) if page.metadata else {},
                "distance": None,
                "relevance": round(min(1.0, 0.2 + 0.8 * score), 4),
                "method": "lexical",
            }
            for score, page, cid in top
        ]

    def delete_by_source_file(self, source_file: str) -> tuple[int, int]:
        """Drop RAM fallback pages and Chroma rows tied to ``source_file`` metadata."""
        key = (source_file or "").strip()
        if not key:
            return (0, 0)
        before_ram = len(self.extracted_pages)
        self.extracted_pages = [p for p in self.extracted_pages if p.source_file != key]
        removed_ram = before_ram - len(self.extracted_pages)
        chroma_removed = 0
        if self._collection is not None:
            try:
                got = self._collection.get(where={"source_file": key}, include=[])
                ids = list(got.get("ids") or [])
                if ids:
                    self._collection.delete(ids=ids)
                    chroma_removed = len(ids)
            except Exception:
                try:
                    self._collection.delete(where={"source_file": key})
                except Exception:
                    pass
        return (removed_ram, chroma_removed)
