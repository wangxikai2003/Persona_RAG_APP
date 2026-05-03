"""Kai `get_db_prompt` 对齐：结构文本与节选截断。"""

import sqlite3

from app.services.sqlite_schema_prompt import get_db_prompt, get_db_prompt_excerpt


def test_get_db_prompt_contains_kai_headings(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE demo (city TEXT, n INT)")
    conn.executemany("INSERT INTO demo VALUES (?, ?)", [(" hk ", 1), ("sh", 2)])
    conn.commit()
    conn.close()
    prompt = get_db_prompt(str(db), max_category_values=10, sample_count=2)
    assert "# 数据库结构信息" in prompt
    assert "## 表名: demo" in prompt
    assert "### 列信息:" in prompt
    assert "### 随机样本数据" in prompt


def test_get_db_prompt_excerpt_truncation(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE demo (blob_col TEXT)")
    conn.execute(
        "INSERT INTO demo VALUES (?)",
        ("x" * 50000,),
    )
    conn.commit()
    conn.close()
    excerpt, truncated = get_db_prompt_excerpt(db, max_chars=800)
    assert truncated is True
    assert len(excerpt) > 780
    assert "【节选截断" in excerpt


def test_get_db_prompt_excerpt_missing_sqlite(tmp_path):
    excerpt, truncated = get_db_prompt_excerpt(tmp_path / "nope.db", max_chars=2000)
    assert truncated is False
    assert "# 数据库结构信息" in excerpt
    assert "尚未生成 SQLite" in excerpt
