"""SQLite 库结构文本（对齐 Kai `parsers/excel_parser.get_db_prompt` 布局与截取规则）。

Kai：`# 数据库结构信息` → 各表的 `## 表名`、`### 列信息`、`### 随机样本数据`；
字符串唯一值：`max_category_values` 阈值内枚举，超限则前五条示例 + 计数。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd


def escape_identifier(identifier: str) -> str:
    """与 Kai `excel_parser.escape_identifier` 一致：方括号包裹标识符。"""
    return f"[{identifier.replace(']', ']]')}]"


def get_database_format(db_path: str) -> dict[str, dict[str, dict[str, Any]]]:
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = [row[0] for row in cursor.fetchall()]
    database_format: dict[str, dict[str, dict[str, Any]]] = {}

    for table in tables:
        cursor.execute(f"PRAGMA table_info({escape_identifier(table)});")
        columns_info = cursor.fetchall()
        table_format: dict[str, dict[str, Any]] = {}

        for col_info in columns_info:
            col_name = col_info[1]
            col_type = col_info[2].upper()
            col_format: dict[str, Any] = {"type": col_type}

            if col_type in ("INTEGER", "REAL", "NUMERIC"):
                try:
                    q = (
                        f"SELECT MIN({escape_identifier(col_name)}), "
                        f"MAX({escape_identifier(col_name)}) FROM {escape_identifier(table)} "
                        f"WHERE {escape_identifier(col_name)} IS NOT NULL;"
                    )
                    cursor.execute(q)
                    min_val, max_val = cursor.fetchone()
                    col_format["min"] = min_val
                    col_format["max"] = max_val
                except Exception:  # noqa: BLE001
                    col_format["min"] = None
                    col_format["max"] = None
            else:
                try:
                    q = (
                        f"SELECT DISTINCT {escape_identifier(col_name)} FROM {escape_identifier(table)} "
                        f"WHERE {escape_identifier(col_name)} IS NOT NULL;"
                    )
                    cursor.execute(q)
                    values = {row[0] for row in cursor.fetchall()}
                    col_format["values"] = values
                except Exception:  # noqa: BLE001
                    col_format["values"] = set()

            table_format[col_name] = col_format

        database_format[table] = table_format

    conn.close()
    return database_format


def get_db_prompt(
    db_path: str,
    max_category_values: int = 10,
    sample_count: int = 3,
) -> str:
    """与 Kai `get_db_prompt` 相同逻辑（中文版式）。"""
    database_format = get_database_format(db_path)
    conn = sqlite3.connect(db_path)

    prompt_parts: list[str] = ["# 数据库结构信息\n"]

    for table_name, columns in database_format.items():
        prompt_parts.append(f"\n## 表名: {table_name}\n")
        prompt_parts.append("\n### 列信息:\n")

        for col_name, col_info in columns.items():
            col_type = col_info["type"]
            prompt_parts.append(f"\n- **{col_name}** ({col_type})")

            if col_type in ("INTEGER", "REAL", "NUMERIC"):
                min_val = col_info.get("min")
                max_val = col_info.get("max")
                if min_val is not None and max_val is not None:
                    prompt_parts.append(f"\n  - 值域: {{ x | {min_val} <= x <= {max_val} }}")
            else:
                values = col_info.get("values", set())
                if values:
                    if len(values) <= max_category_values:
                        values_str = ", ".join(f'"{v}"' for v in sorted(values))
                        prompt_parts.append(f"\n  - 可能的值: {values_str}")
                    else:
                        sample_values = list(sorted(values))[:5]
                        values_str = ", ".join(f'"{v}"' for v in sample_values)
                        prompt_parts.append(f"\n  - 示例值: {values_str} (共{len(values)}个不同值)")

        prompt_parts.append(f"\n### 随机样本数据 ({sample_count}条):\n")
        try:
            query = f"SELECT * FROM {escape_identifier(table_name)} ORDER BY RANDOM() LIMIT ?;"
            df_sample = pd.read_sql_query(query, conn, params=(sample_count,))

            for idx, row in df_sample.iterrows():
                prompt_parts.append(f"\n**样本 {idx + 1}:**\n")
                for cname, value in row.items():
                    prompt_parts.append(f"  - {cname}: {value}\n")
        except Exception as exc:  # noqa: BLE001
            prompt_parts.append(f"\n  无法获取样本数据: {exc}\n")

    conn.close()
    return "".join(prompt_parts)


def get_db_prompt_excerpt(
    db_path: str | Path,
    *,
    max_chars: int = 12_000,
    max_category_values: int = 10,
    sample_count: int = 3,
) -> tuple[str, bool]:
    """返回 `(节选文本, truncated)`。"""
    p = Path(db_path)
    if not p.is_file():
        return (
            "# 数据库结构信息\n\n"
            "（尚未生成 SQLite：`data.db` 不存在或未导入表格。请先执行「Excel / CSV → SQLite」导入；"
            "生成后与 Kai `parsers/excel_parser.get_db_prompt` 版式一致。）\n",
            False,
        )
    raw = get_db_prompt(str(p), max_category_values=max_category_values, sample_count=sample_count)
    if len(raw) <= max_chars:
        return raw, False
    clipped = raw[:max_chars].rstrip()
    footer = (
        f"\n\n…\n---\n"
        f"【节选截断 · 本条仅展示前 {max_chars} 字符】\n"
        f"全文共约 {len(raw)} 字符；规则对齐 Kai：`max_category_values={max_category_values}`，"
        f"`random sample per table × {sample_count}`。\n"
    )
    return clipped + footer, True
