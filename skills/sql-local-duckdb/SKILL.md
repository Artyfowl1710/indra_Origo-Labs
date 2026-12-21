---
name: sql-local-duckdb
description: Query local CSV, JSON, SQLite, or Parquet files via stdlib sqlite3 (zero install) or uv run --with duckdb.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# SQL Local & DuckDB

Run analytical SQL locally with zero wasted installs.

## Workflow
1. Choose the lightest engine:
   - SQLite `.db` or small CSV/JSON: use Python stdlib `sqlite3` (zero install).
   - Parquet or large multi-CSV joins: `uv run --with duckdb python -c "..."`.
2. Inspect table schema / CSV headers first (`PRAGMA table_info(t)` or `DESCRIBE SELECT * FROM 'file.csv'`).
3. Run read-only queries with `LIMIT 25` while exploring so output stays compact.
4. For saved query results, write CSV or Markdown table into `outputs/query_result.csv` or `outputs/query_result.md`.
5. Confirm `exit_code == 0`, row count, and disk existence of any output file.

## Guardrails
- Never mutate a user's production SQLite DB without explicit approval; open read-only (`?mode=ro`) when inspecting.
- Keep printed rows small to protect 32K context windows.
