"""Translate ddl/hive_iceberg/*.sql into ddl/trino_iceberg/*.sql.

One-shot port for catalog iceberg-base. Hive sources stay in place.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "ddl" / "hive_iceberg"
DEST = ROOT / "ddl" / "trino_iceberg"
CATALOG = "iceberg-base"
SCHEMAS = ("car_insurance_claims", "underwriting", "retirement_distributions")
AUDIT_TABLES = {"agent_run_audit", "agent_run_evidence"}
AUDIT_NOTE = (
    "-- High-volume production should partition by day or hour instead of run_id.\n"
)

CREATE_RE = re.compile(
    r"CREATE\s+(?:EXTERNAL\s+)?TABLE\s+IF\s+NOT\s+EXISTS\s+"
    r"([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\s*\(",
    re.IGNORECASE,
)
ALTER_RE = re.compile(
    r"ALTER\s+TABLE\s+([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\s+"
    r"ADD\s+COLUMNS\s*\(",
    re.IGNORECASE,
)
QUALIFY_RE = re.compile(
    r"\b(" + "|".join(SCHEMAS) + r")\.([A-Za-z_][A-Za-z0-9_]*)\b"
)
CAST_RE = re.compile(
    r"CAST\s*\(\s*'([^']*)'\s+AS\s+TIMESTAMP\s*\)",
    re.IGNORECASE,
)
DROP_HEAD = re.compile(
    r"(CREATE\s+DATABASE|USE|INVALIDATE\s+METADATA|REFRESH|SET)\b",
    re.IGNORECASE,
)


def mask_comments(sql: str) -> tuple[str, list[str]]:
    out: list[str] = []
    comments: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end
            comments.append(sql[i:end])
            out.append(f"\x00C{len(comments) - 1}\x00")
            i = end
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end < 0 else end + 2
            comments.append(sql[i:end])
            out.append(f"\x00C{len(comments) - 1}\x00")
            i = end
        elif sql[i] == "'":
            out.append("'")
            i += 1
            while i < n:
                if sql.startswith("''", i):
                    out.append("''")
                    i += 2
                    continue
                out.append(sql[i])
                if sql[i] == "'":
                    i += 1
                    break
                i += 1
        else:
            out.append(sql[i])
            i += 1
    return "".join(out), comments


def unmask(sql: str, comments: list[str]) -> str:
    def repl(match: re.Match[str]) -> str:
        return comments[int(match.group(1))]

    return re.sub(r"\x00C(\d+)\x00", repl, sql)


def blank_strings(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "'":
            out.append(" ")
            i += 1
            while i < len(text):
                if text.startswith("''", i):
                    out.append("  ")
                    i += 2
                    continue
                out.append(" ")
                if text[i] == "'":
                    i += 1
                    break
                i += 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def find_semicolon(text: str, start: int) -> int:
    blank = blank_strings(text)
    idx = blank.find(";", start)
    if idx < 0:
        raise ValueError("statement has no semicolon")
    return idx


def match_paren(text: str, open_at: int) -> int:
    blank = blank_strings(text)
    depth = 0
    for i in range(open_at, len(blank)):
        if blank[i] == "(":
            depth += 1
        elif blank[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    raise ValueError("unbalanced parenthesis")


def split_top(body: str) -> list[str]:
    blank = blank_strings(body)
    parts: list[str] = []
    start = 0
    depth = 0
    for i, ch in enumerate(blank):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(body[start:i].strip())
            start = i + 1
    tail = body[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def rewrite_types(text: str) -> str:
    blank = blank_strings(text)
    pieces: list[str] = []
    last = 0
    for match in re.finditer(r"\bSTRING\b|\bINT\b|\bTIMESTAMP\b", blank):
        pieces.append(text[last:match.start()])
        word = match.group(0).upper()
        if word == "STRING":
            pieces.append("VARCHAR")
        elif word == "INT":
            pieces.append("INTEGER")
        else:
            rest = blank[match.end(): match.end() + 8]
            pieces.append("TIMESTAMP" if rest.lstrip().startswith("(") else "TIMESTAMP(6)")
        last = match.end()
    pieces.append(text[last:])
    return "".join(pieces)


def qualify_idents(text: str) -> str:
    blank = blank_strings(text)
    pieces: list[str] = []
    last = 0
    for match in QUALIFY_RE.finditer(blank):
        pieces.append(text[last:match.start()])
        pieces.append(f'"{CATALOG}"."{match.group(1)}".{match.group(2)}')
        last = match.end()
    pieces.append(text[last:])
    return "".join(pieces)


def timestamp_literal(raw: str) -> str:
    if "." not in raw:
        raw = raw + ".000000"
    else:
        head, frac = raw.split(".", 1)
        raw = head + "." + frac.ljust(6, "0")[:6]
    return f"TIMESTAMP '{raw}'"


def norm_partition(expr: str) -> str:
    expr = expr.strip().rstrip(",")
    match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\((.+)\)", expr)
    if not match:
        return expr
    name = match.group(1).lower()
    args = [part.strip() for part in split_top(match.group(2))]
    # Hive/Spark is bucket(num_buckets, column). Trino Iceberg is bucket(column, num_buckets).
    if name == "bucket" and len(args) == 2 and args[0].isdigit():
        args = [args[1], args[0]]
    return f"{name}({', '.join(args)})"


def rewrite_create(stmt: str) -> str:
    match = CREATE_RE.search(stmt)
    if not match:
        return stmt
    schema, table = match.group(1), match.group(2)
    open_at = match.end() - 1
    close_at = match_paren(stmt, open_at)
    columns = rewrite_types(stmt[open_at + 1: close_at])
    tail = stmt[close_at + 1:]
    tail_blank = blank_strings(tail)
    comment_sql = ""
    comment = re.search(r"COMMENT\s*('(?:''|[^'])*')", tail, re.IGNORECASE)
    if comment:
        comment_sql = "\nCOMMENT " + comment.group(1)
    parts: list[str] = []
    part = re.search(r"PARTITIONED\s+BY\s+SPEC\s*\(", tail_blank, re.IGNORECASE)
    if part:
        open_paren = tail.find("(", part.start())
        body = tail[open_paren + 1: match_paren(tail, open_paren)]
        parts = [norm_partition(item) for item in split_top(body) if item.strip()]
    with_items = ["format = 'PARQUET'", "format_version = 2"]
    if parts:
        rendered = ", ".join("'" + item.replace("'", "''") + "'" for item in parts)
        with_items.append(f"partitioning = ARRAY[{rendered}]")
    prefix = AUDIT_NOTE if table in AUDIT_TABLES else ""
    leading = stmt[: match.start()]
    return (
        f"{leading}{prefix}CREATE TABLE IF NOT EXISTS "
        f'"{CATALOG}"."{schema}".{table} ({columns}\n)'
        f"{comment_sql}\nWITH (\n  " + ",\n  ".join(with_items) + "\n);"
    )


def rewrite_creates(text: str) -> str:
    out: list[str] = []
    i = 0
    while True:
        match = CREATE_RE.search(text, i)
        if not match:
            out.append(text[i:])
            break
        out.append(text[i: match.start()])
        end = find_semicolon(text, match.start())
        out.append(rewrite_create(text[match.start(): end + 1]))
        i = end + 1
    return "".join(out)


def rewrite_alter(stmt: str) -> str:
    match = ALTER_RE.search(stmt)
    if not match:
        return stmt
    schema, table = match.group(1), match.group(2)
    open_at = match.end() - 1
    close_at = match_paren(stmt, open_at)
    columns = split_top(stmt[open_at + 1: close_at])
    leading = stmt[: match.start()]
    lines = []
    for column in columns:
        lines.append(
            f'{leading}ALTER TABLE "{CATALOG}"."{schema}".{table} '
            f"ADD COLUMN {rewrite_types(column)};"
        )
    return "\n".join(lines)


def rewrite_alters(text: str) -> str:
    out: list[str] = []
    i = 0
    while True:
        match = ALTER_RE.search(text, i)
        if not match:
            out.append(text[i:])
            break
        out.append(text[i: match.start()])
        end = find_semicolon(text, match.start())
        out.append(rewrite_alter(text[match.start(): end + 1]))
        i = end + 1
    return "".join(out)


def drop_hive_statements(text: str) -> str:
    parts: list[str] = []
    buf: list[str] = []
    blank = blank_strings(text)
    for i, ch in enumerate(text):
        if blank[i] == ";":
            stmt = "".join(buf)
            head = re.sub(r"\x00C\d+\x00", "", stmt).strip()
            if DROP_HEAD.match(head):
                parts.append(re.match(r"^(\s*(?:\x00C\d+\x00\s*)*)", stmt).group(1))
            else:
                parts.append(stmt + ";")
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf)
    if tail.strip():
        parts.append(tail)
    return "".join(parts)


def convert(sql: str) -> str:
    # Hive string escapes. Trino uses a doubled quote.
    sql = sql.replace("\\'", "''")
    masked, comments = mask_comments(sql)
    masked = drop_hive_statements(masked)
    masked = rewrite_creates(masked)
    masked = rewrite_alters(masked)
    masked = re.sub(r"\bINSERT\s+INTO\s+TABLE\b", "INSERT INTO", masked, flags=re.IGNORECASE)
    masked = qualify_idents(masked)
    masked = CAST_RE.sub(lambda m: timestamp_literal(m.group(1)), masked)
    masked = re.sub(r"CAST\s*\(\s*NULL\s+AS\s+STRING\s*\)", "NULL", masked, flags=re.IGNORECASE)
    masked = re.sub(
        r"\bCURRENT_TIMESTAMP\s*\(\s*\)",
        "CURRENT_TIMESTAMP",
        masked,
        flags=re.IGNORECASE,
    )
    masked = re.sub(r"\$\{var:[^}]*\}", "", masked)
    return unmask(masked, comments)


def schemas_sql() -> str:
    lines = [
        "-- Schemas in catalog iceberg-base.",
        "-- car_insurance_claims is shared by claims and FNOL.",
        "-- ddl/hive_iceberg/ stays until these scripts are applied on Trino",
        "-- and the seed rows are selected back.",
        "",
    ]
    for schema in SCHEMAS:
        lines.append(f'CREATE SCHEMA IF NOT EXISTS "{CATALOG}"."{schema}";')
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / "00_schemas.sql").write_text(schemas_sql(), encoding="utf-8")
    for src in sorted(SRC.glob("*.sql")):
        text = convert(src.read_text(encoding="utf-8"))
        if not text.endswith("\n"):
            text += "\n"
        (DEST / src.name).write_text(text, encoding="utf-8")
        print(src.name)


if __name__ == "__main__":
    main()
