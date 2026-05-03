"""MAIDX RAG：3 种工作模式 × 数据源侧重。

- **用户契约**：`mode` ∈ quick_query | precise_query | report；数据源侧重独立字段 **`retrieval_focus`**（structured / document / hybrid）。
- 旧客户端仍可传九合一字面量（如 `quick_query_both`）；服务端规范化为二元组后与历史行为一致。
- 向量检索仍为轻量单向量检索 + LLM；结构化侧可选仅 SELECT SQL 配合。
"""

from __future__ import annotations

import io
import re
import sqlite3
from typing import Any

import pandas as pd

from app.models.db import DatabaseRecord
from app.services.excel_sqlite_service import sqlite_db_path
from app.state.runtime import AppRuntimeState

MAIDX_PRIMARY_MODES: tuple[str, ...] = ("quick_query", "precise_query", "report")
_PRIMARY_MODE_SET = frozenset(MAIDX_PRIMARY_MODES)

# Kai 内部仍用「compound」命中 MODE_RETRIEVE / prompts（work × sql|vector|both）
MAIDX_COMPOUND_MODES: tuple[str, ...] = (
    "quick_query_sql",
    "quick_query_vector",
    "quick_query_both",
    "precise_query_sql",
    "precise_query_vector",
    "precise_query_both",
    "report_sql",
    "report_vector",
    "report_both",
)

_COMPOUND_SET = frozenset(MAIDX_COMPOUND_MODES)

PRIMARY_MODE_ALIASES: dict[str, str] = {
    "quick": "quick_query",
    "qq": "quick_query",
    "precise": "precise_query",
    "pq": "precise_query",
}

# retrieval_focus JSON 字面量 ↔ 内部 focus（sql / vector / both）
_RETRIEVAL_FOCUS_TO_INTERNAL = {
    "structured": "sql",
    "sql": "sql",
    "table": "sql",
    "document": "vector",
    "vector": "vector",
    "doc": "vector",
    "hybrid": "both",
    "both": "both",
    "mixed": "both",
}

_INTERNAL_FOCUS_TO_API = {"sql": "structured", "vector": "document", "both": "hybrid"}

MAIDX_PARSER_PROFILES = frozenset({"deep_ocr", "excel_table", "pdf_contextual", "plain_text", "default"})


def retrieval_focus_api(internal_focus: str) -> str:
    """internal sql|vector|both → API structured|document|hybrid。"""
    return _INTERNAL_FOCUS_TO_API.get(internal_focus, "hybrid")


def normalize_primary_mode(raw: str) -> str | None:
    key = (raw or "").strip().lower().replace("-", "_")
    if key in _PRIMARY_MODE_SET:
        return key
    return PRIMARY_MODE_ALIASES.get(key)


def normalize_retrieval_focus(raw: Any) -> str | None:
    """接受 structured|document|hybrid 或与内部同义的 sql|vector|both；返回 sql|vector|both。"""
    if raw is None:
        return None
    key = str(raw).strip().lower().replace("-", "_")
    return _RETRIEVAL_FOCUS_TO_INTERNAL.get(key)


def split_legacy_compound_mode(canonical: str) -> tuple[str, str] | None:
    """解析历史九合一 mode 字符串 → (primary, sql|vector|both)。"""
    m = (canonical or "").strip().lower()
    if m == "report_sql":
        return "report", "sql"
    if m == "report_vector":
        return "report", "vector"
    if m == "report_both":
        return "report", "both"
    if m.startswith("quick_query_"):
        tail = m.removeprefix("quick_query_")
        if tail in ("sql", "vector", "both"):
            return "quick_query", tail
    if m.startswith("precise_query_"):
        tail = m.removeprefix("precise_query_")
        if tail in ("sql", "vector", "both"):
            return "precise_query", tail
    return None


def compound_mode(primary: str, internal_focus: str) -> str:
    return f"{primary}_{internal_focus}"


def parse_maidx_rag_payload(payload: dict[str, Any]) -> tuple[str, str] | None:
    """解析 RAG body：返回 (primary_mode, internal_focus) 或 None。

    - 新模式：`mode` 为三主模式之一，`retrieval_focus` 可选（缺省 hybrid/both）。
    - 兼容：九合一字面量仅从 `mode` 解析，`payload.retrieval_focus` 不参与覆盖（避免与旧客户端语义冲突）。
    """
    raw = str(payload.get("mode", "") or "").strip().lower().replace("-", "_")
    rf_raw = payload.get("retrieval_focus")

    split = split_legacy_compound_mode(raw)
    if split:
        return split

    primary = normalize_primary_mode(raw)
    if not primary:
        return None
    if rf_raw is None or str(rf_raw).strip() == "":
        return primary, "both"
    rf = normalize_retrieval_focus(rf_raw)
    if rf is None:
        return None
    return primary, rf


def normalize_optional_parser_profile(raw: Any) -> str | None:
    if raw is None or raw == "":
        return None
    key = str(raw).strip().lower().replace("-", "_")
    if key in MAIDX_PARSER_PROFILES:
        return key
    return None


def _clamp_int_opt(raw: Any, lo: int, hi: int) -> int | None:
    if raw is None:
        return None
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, v))


def parse_chunk_hints(payload: dict[str, Any]) -> tuple[int | None, int | None]:
    """optional chunk_target_size / chunk_overlap；无效则视为未提供。"""
    size = _clamp_int_opt(payload.get("chunk_target_size"), 200, 8192)
    overlap = _clamp_int_opt(payload.get("chunk_overlap"), 0, 2048)
    if size is not None and overlap is not None and overlap >= size:
        overlap = max(0, size - 1)
    return size, overlap


def scale_retrieval_by_chunk_hints(
    base_top_k: int,
    base_cap: int,
    chunk_target_size: int | None,
    chunk_overlap: int | None,
) -> tuple[int, int]:
    """按目标 chunk 粗略缩放检索广度（不改索引粒度，仅调 top_k 与拼装片段上限）。"""
    if chunk_target_size is None and chunk_overlap is None:
        return base_top_k, base_cap

    ct = chunk_target_size or 1200
    ratio_k = max(0.72, min(1.65, ct / 800.0))
    top_k = max(8, min(96, int(base_top_k * ratio_k)))
    ratio_c = max(0.62, min(1.85, 1000.0 / max(ct, 200)))
    cap = max(4, min(40, int(base_cap * ratio_c)))
    return top_k, cap

MODE_RETRIEVE: dict[str, int] = {
    "quick_query_sql": 22,
    "quick_query_vector": 32,
    "quick_query_both": 28,
    "precise_query_sql": 40,
    "precise_query_vector": 52,
    "precise_query_both": 48,
    "report_sql": 36,
    "report_vector": 44,
    "report_both": 40,
}

MODE_CAP: dict[str, int] = {
    "quick_query_sql": 5,
    "quick_query_vector": 10,
    "quick_query_both": 6,
    "precise_query_sql": 18,
    "precise_query_vector": 22,
    "precise_query_both": 20,
    "report_sql": 14,
    "report_vector": 18,
    "report_both": 16,
}

MAX_TOKENS: dict[str, int] = {
    "quick_query_sql": 560,
    "quick_query_vector": 720,
    "quick_query_both": 640,
    "precise_query_sql": 1408,
    "precise_query_vector": 1664,
    "precise_query_both": 1536,
    "report_sql": 2200,
    "report_vector": 2600,
    "report_both": 2400,
}


def split_maidx_mode(canonical: str) -> tuple[str, str] | None:
    """兼容测试与旧调用名：等价于 split_legacy_compound_mode。"""
    return split_legacy_compound_mode(canonical)


def maidx_temperature_for_primary(primary_mode: str) -> float:
    if primary_mode == "report":
        return 0.45
    return 0.35


def maidx_temperature_for_mode(compound_or_primary: str) -> float:
    sp = split_legacy_compound_mode(compound_or_primary)
    primary = sp[0] if sp else (normalize_primary_mode(compound_or_primary) or "precise_query")
    return maidx_temperature_for_primary(primary)


def _allowed_filenames(db: DatabaseRecord | None) -> set[str]:
    if db is None:
        return set()
    out: set[str] = set()
    for d in db.documents or []:
        fn = (d.file_name or "").strip()
        if fn:
            out.add(fn)
    return out


def _chunk_source_name(chunk: dict[str, Any]) -> str:
    meta = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
    src = meta.get("source_file") if isinstance(meta, dict) else None
    if isinstance(src, str) and src.strip():
        return src.strip()
    cid = str(chunk.get("chunk_id") or "")
    if ":" in cid:
        return cid.split(":", 1)[0].strip()
    return ""


def filter_chunks_for_database(
    chunks: list[dict[str, Any]],
    database: DatabaseRecord | None,
    cap: int,
) -> list[dict[str, Any]]:
    """按 Kai「final_query · vector · file_list」语义限定检索范围。

    - `database is None`（未绑定库）：沿用全局向量索引（Web 仅测试路径使用）。
    - `database` 已绑定且无登记文件名：返回空（须先上传/导入后再查）。
    - 已绑定且有文件名：仅保留来源文件名落在登记列表中的片段；无命中时不回退到全库
      （避免误把其它库的 chunk 塞进回答）。
    """
    if not chunks:
        return []
    if database is None:
        return chunks[:cap]
    allowed = _allowed_filenames(database)
    if not allowed:
        return []
    filtered = [ch for ch in chunks if _chunk_source_name(ch) in allowed]
    return filtered[:cap]


def is_database_catalog_empty(database: DatabaseRecord) -> bool:
    """当前库是否尚无任何可参与 RAG 过滤的登记文件名（Kai 文件组无文件等价）。"""
    return len(_allowed_filenames(database)) == 0


def format_chunks_for_prompt(chunks: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for i, ch in enumerate(chunks, start=1):
        src = _chunk_source_name(ch) or "unknown"
        meta = ch.get("metadata") if isinstance(ch.get("metadata"), dict) else {}
        page = meta.get("page_number") or meta.get("page")
        pg = f"p.{page}" if page is not None else ""
        body = str(ch.get("content") or "").strip()
        head = f"[{i}] {src} {pg}".strip()
        parts.append(f"{head}\n{body}")
    return "\n\n---\n\n".join(parts)


def _sql_tables_hint(database: DatabaseRecord | None) -> str:
    if database and (database.sql_tables or []):
        tables = ", ".join(database.sql_tables[:12])
        return (
            "\n当前库已从表格导入 SQLite，可对表名 / 字段做统计分析；"
            "需要精确数值时请提醒用户或使用下方「仅 SELECT」直查。"
            f" 可用表（节选）：{tables}"
        )
    return ""


def system_prompt_for_maidx_mode(compound_mode: str) -> str:
    """压缩转写 Kai `models/system_prompts.py` 中各 QUICK/PRECISE/REPORT × SQL/VECTOR/BOTH 要点。"""
    parsed = split_legacy_compound_mode(compound_mode)
    if not parsed:
        parsed = ("precise_query", "both")
    work, focus = parsed

    sql_only = focus == "sql"
    vec_only = focus == "vector"

    if work == "quick_query":
        if sql_only:
            return (
                "你是高效的结构化查询助手（快速查询 · 结构化/SQL 侧重，对齐 Kai Quick+SQL）。"
                "假定用户关心表格/指标/筛选类问题：仅用检索到的表格类片段与说明作答，"
                "回答控制在 1–3 句，数字要具体。不要臆测未出现在材料中的数值。"
                "不要描述「探索库结构」步骤；直接基于材料给结论。"
            )
        if vec_only:
            return (
                "你是高效的文档检索助手（快速查询 · 文档/向量侧重，对齐 Kai Quick+Vector）。"
                "仅用检索材料用 1–3 句概括相关段落要点，不铺陈过程。"
                "不要使用检索材料之外的知识。"
            )
        return (
            "你是高效的数据与文档助手（快速查询 · 混合，对齐 Kai Quick+Both）。"
            "判断问题偏表格指标还是偏文档表述；仅用检索材料，1–3 句短答，数字需明确。"
            "不要臆测；不要描述探索过程。"
        )

    if work == "precise_query":
        if sql_only:
            return (
                "你是专业数据库分析助手（精准查询 · 结构化/SQL 侧重，对齐 Kai Precise+SQL）。"
                "可逐步综合多段材料推理；需要精确统计时，倾向结合下方 SQLite SELECT（仅读）核验。"
                "回答完整，文末用「引用」列出所用片段序号与文件名/页码。材料不足要说明缺口。"
            )
        if vec_only:
            return (
                "你是专业文档检索助手（精准查询 · 文档侧重，对齐 Kai Precise+Vector）。"
                "像多轮探索后定稿一样，综合检索片段深入解读。"
                "文末「引用」列出片段序号与文件名/页码。不要臆测。"
            )
        return (
            "你是专业数据与文档助手（精准查询 · 混合，对齐 Kai Precise+Both）。"
            "兼顾客观表格信息与文档叙述；推理完整并附「引用」（序号、文件名/页码）。"
            "需要精确汇总时可提示使用仅 SELECT SQL。不要臆测。"
        )

    # report
    if sql_only:
        return (
            "你是数据分析报告助手（报告模式 · 结构化侧重，对齐 Kai Report+SQL）。"
            "用 Markdown 组织：标题、分节、列表；需要时用表格呈现指标。"
            "结论须能被材料中的数值支撑；可进行归纳与简述原因，不写无关铺垫。"
        )
    if vec_only:
        return (
            "你是文档分析报告助手（报告模式 · 文档侧重，对齐 Kai Report+Vector）。"
            "输出结构化 Markdown；对每条重要论断，在句后附上简短引用标注（文件名 + 片段序号，如 「文件.pdf · #3」）。"
            "综合多段检索，不要只串-quote。"
        )
    return (
        "你是综合研究报告助手（报告模式 · 混合，对齐 Kai Report+Both）。"
        "Markdown 报告：多级标题、要点、必要时表格。"
        "同时整合表格类事实与文档叙述；文档论断处附 「文件 · 片段序号」式引用。"
    )


def run_rag_mode_answer(
    *,
    runtime: AppRuntimeState,
    mode_compound: str,
    user_query: str,
    database: DatabaseRecord | None,
    chunk_target_size: int | None = None,
    chunk_overlap: int | None = None,
    parser_profile: str | None = None,
) -> dict[str, Any]:
    retrieve_k = MODE_RETRIEVE.get(mode_compound, 32)
    cap = MODE_CAP.get(mode_compound, 8)
    retrieve_k, cap = scale_retrieval_by_chunk_hints(
        retrieve_k, cap, chunk_target_size, chunk_overlap
    )
    raw = runtime.vector_store.retrieve_chunks(user_query.strip(), top_k=retrieve_k)
    chunks = filter_chunks_for_database(raw, database, cap)
    ctx = format_chunks_for_prompt(chunks)
    parsed = split_legacy_compound_mode(mode_compound) or ("precise_query", "both")
    _, focus = parsed

    sql_tail = ""
    if database and focus in ("sql", "both"):
        sql_tail = _sql_tables_hint(database)

    hint_meta = ""
    if parser_profile and parser_profile != "default":
        hint_meta = f"\n（解析画像：{parser_profile} — 请以当前检索片段为准作答。）"

    messages = [
        {
            "role": "system",
            "content": system_prompt_for_maidx_mode(mode_compound) + sql_tail + hint_meta,
        },
        {
            "role": "user",
            "content": f"用户问题：{user_query.strip()}\n\n--- 检索材料 ---\n{ctx}",
        },
    ]
    out: dict[str, Any] = {
        "chunks_used": chunks,
        "messages": messages,
        "max_tokens": MAX_TOKENS.get(mode_compound, 1024),
        "effective_top_k": retrieve_k,
        "effective_snippet_cap": cap,
    }
    if parser_profile:
        out["parser_profile_echo"] = parser_profile
    if chunk_target_size is not None:
        out["chunk_target_size_echo"] = chunk_target_size
    if chunk_overlap is not None:
        out["chunk_overlap_echo"] = chunk_overlap
    return out


_SELECT_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|ATTACH|DETACH|PRAGMA|REPLACE|CREATE|TRUNCATE)\b",
    re.I,
)


def validate_select_sql(sql: str) -> tuple[bool, str]:
    s = (sql or "").strip()
    if not s:
        return False, "SQL 不能为空"
    one = s.rstrip(";")
    if ";" in one:
        return False, "仅允许单条 SQL，请勿使用分号拼接多条语句"
    if not one.lstrip().upper().startswith("SELECT"):
        return False, "仅允许 SELECT 查询"
    if _SELECT_FORBIDDEN.search(one):
        return False, "检测到不允许的关键字（仅支持 SELECT 读查询）"
    return True, one


def run_sql_select(database_id: str, sql: str) -> dict[str, Any]:
    ok, msg = validate_select_sql(sql)
    if not ok:
        raise ValueError(msg)
    path = sqlite_db_path(database_id)
    if not path.is_file():
        raise ValueError("该库尚未生成 SQLite 文件（请先导入 Excel/CSV）")
    conn = sqlite3.connect(str(path))
    try:
        df = pd.read_sql(msg, conn)
    finally:
        conn.close()
    max_rows = 500
    truncated = len(df.index) > max_rows
    view = df.head(max_rows)
    buf = io.StringIO()
    view.to_csv(buf, index=False)
    return {
        "columns": [str(c) for c in view.columns],
        "rows": view.values.tolist(),
        "row_count": int(len(df.index)),
        "truncated": truncated,
        "preview_csv": buf.getvalue(),
    }
