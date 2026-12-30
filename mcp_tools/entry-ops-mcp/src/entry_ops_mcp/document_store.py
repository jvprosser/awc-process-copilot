"""Pack-independent document store: CDF HTTPS client plus Iceberg metadata."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any
from uuid import uuid4

from entry_ops_core.entry import resolve_pack, session_dir
from entry_ops_core.named_catalog import load_catalog
from entry_ops_core.pack import load_pack
from entry_ops_mcp.audit_writer import (
    append_agent_audit_evidence,
    validate_run_id,
)
from entry_ops_mcp.sql_utils import get_agent_ops_schema, qualify, sql_quote
from entry_ops_mcp.stub_store import is_cdf_stub_mode, is_stub_mode

_DEFAULT_MAX_BYTES = 262144
_DEFAULT_OUTBOUND = frozenset({"letter", "sms"})
_TIMEOUT = 20
_RETRY_STATUS = {502, 503, 504}
_READ_MIME_PREFIXES = ("text/",)
_READ_MIME_EXACT = frozenset({"application/json", "application/xml"})
_LIST_COLUMNS = (
    "document_id",
    "direction",
    "doc_type",
    "mime_type",
    "content_uri",
    "object_version_id",
    "sha256",
    "byte_size",
    "ocr_confidence",
    "source_system",
    "created_at",
)


def _fail(error: str, **extra: Any) -> dict[str, Any]:
    payload = {"ok": False, "error": error}
    payload.update(extra)
    return payload


def _entry_id_str(entry_id: str | int) -> str:
    if isinstance(entry_id, bool):
        raise ValueError("entry_id must not be a boolean")
    text = str(entry_id).strip()
    if not text:
        raise ValueError("entry_id is required")
    return text


def _load_resolved_pack(pack_id: str):
    pack_key = str(pack_id or "").strip()
    if not pack_key:
        raise ValueError("pack_id is required")
    return load_pack(resolve_pack(pack_key))


def _require_pack_entry(pack_id: str, entry_type: str):
    pack = _load_resolved_pack(pack_id)
    expected = str(pack.entry_type or "").strip()
    given = str(entry_type or "").strip()
    if not given or given != expected:
        raise ValueError("pack_id and entry_type are not a legal pair")
    return pack


def _catalog(pack_id: str) -> dict[str, Any]:
    return load_catalog(resolve_pack(pack_id) / "catalog" / "catalog.yaml")


def _is_fixture(pack_id: str) -> bool:
    return str(_catalog(pack_id).get("package") or "") == "fixtures"


def _document_schema() -> str:
    return get_agent_ops_schema()


def _document_table() -> str:
    return f"{qualify(_document_schema())}.entry_document"


def _artifact_bucket() -> str:
    return (os.getenv("ARTIFACT_BUCKET") or "awc-agent-artifacts").strip()


def _artifact_prefix() -> str:
    return (os.getenv("ARTIFACT_PREFIX") or "docs").strip().strip("/")


def _created_by() -> str:
    token = (os.getenv("CDF_DOC_GATEWAY_TOKEN") or os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or "").strip()
    if not token:
        return "unknown"
    try:
        from entry_ops_mcp.trino_db import _jwt_sub

        principal = _jwt_sub(token)
    except Exception:
        return "unknown"
    return principal or "unknown"


def _documents_policy(pack) -> tuple[frozenset[str], int]:
    raw = pack.raw.get("documents") if isinstance(pack.raw, dict) else None
    if not isinstance(raw, dict):
        return _DEFAULT_OUTBOUND, _DEFAULT_MAX_BYTES
    allowed = raw.get("allowed_outbound_types")
    if isinstance(allowed, (list, tuple, set)) and allowed:
        types = frozenset(str(item).strip().lower() for item in allowed if str(item).strip())
    else:
        types = _DEFAULT_OUTBOUND
    max_bytes = raw.get("max_outbound_bytes", _DEFAULT_MAX_BYTES)
    try:
        limit = int(max_bytes)
    except (TypeError, ValueError) as exc:
        raise ValueError("documents.max_outbound_bytes must be an integer") from exc
    if limit <= 0:
        raise ValueError("documents.max_outbound_bytes must be positive")
    return types, limit


def _gateway_token() -> str:
    token = (
        os.getenv("CDF_DOC_GATEWAY_TOKEN")
        or os.getenv("KNOX_JWT")
        or os.getenv("TRINO_JWT")
        or ""
    ).strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise ValueError("CDF bearer token is missing")
    return token


def _gateway_base() -> str:
    host = (os.getenv("CDF_DOC_GATEWAY_HOST") or "").strip()
    if not host or "://" in host or "/" in host or host.endswith("/"):
        raise ValueError("CDF_DOC_GATEWAY_HOST is missing or invalid")
    scheme = (os.getenv("CDF_DOC_GATEWAY_SCHEME") or "https").strip().lower()
    if scheme not in {"https", "http"}:
        raise ValueError("CDF_DOC_GATEWAY_SCHEME must be https or http")
    port_text = (os.getenv("CDF_DOC_GATEWAY_PORT") or "443").strip()
    if not port_text.isdigit():
        raise ValueError("CDF_DOC_GATEWAY_PORT must be numeric")
    port = int(port_text)
    if port < 1 or port > 65535:
        raise ValueError("CDF_DOC_GATEWAY_PORT must be 1..65535")
    return f"{scheme}://{host}:{port}"


def validate_content_uri(content_uri: str) -> str:
    uri = str(content_uri or "").strip()
    bucket = _artifact_bucket()
    prefix = _artifact_prefix()
    allowed = (f"s3://{bucket}/{prefix}/", f"s3a://{bucket}/{prefix}/")
    matched = next((item for item in allowed if uri.startswith(item)), "")
    if not matched:
        raise ValueError("content_uri is outside the artifact prefix")
    if ".." in uri or "~" in uri:
        raise ValueError("content_uri is outside the artifact prefix")
    key = uri[len(matched) :]
    if not key or ".." in key or "~" in key:
        raise ValueError("content_uri key is invalid")
    if any(ch.isspace() or ord(ch) < 32 for ch in key):
        raise ValueError("content_uri key is invalid")
    return key


def _http(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    body: bytes | None = None,
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read() if exc.fp is not None else b""


class CdfDocumentClient:
    """HTTPS client for the CDF document gateway. No S3 or Kafka SDKs."""

    def publish_outbound_document(
        self,
        *,
        content: str,
        mime_type: str,
        headers: dict[str, str],
        sha256: str,
    ) -> dict[str, Any]:
        token = _gateway_token()
        url = f"{_gateway_base()}/v1/documents/outbound"
        request_headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": mime_type,
            **headers,
        }
        body = content.encode("utf-8")
        last_error = "CDF outbound write failed"
        for attempt in range(3):
            try:
                status, raw = _http("POST", url, headers=request_headers, body=body)
            except (TimeoutError, socket.timeout, urllib.error.URLError) as exc:
                last_error = f"CDF outbound timeout: {exc}"
                if attempt < 2:
                    continue
                raise ValueError(last_error) from exc
            if status in _RETRY_STATUS and attempt < 2:
                last_error = f"CDF outbound HTTP {status}"
                continue
            if status != 201:
                raise ValueError(f"CDF outbound HTTP {status}")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("CDF outbound response is not JSON") from exc
            if not isinstance(payload, dict) or payload.get("ok") is not True:
                raise ValueError("CDF outbound response ok is not true")
            version = str(payload.get("object_version_id") or "").strip()
            uri = str(payload.get("content_uri") or "").strip()
            digest = str(payload.get("sha256") or "").strip()
            if not version:
                raise ValueError("CDF outbound object_version_id is missing")
            validate_content_uri(uri)
            if digest != sha256:
                raise ValueError("CDF outbound sha256 mismatch")
            nifi = payload.get("nifi_flowfile_uuid", "")
            if nifi in (None, ""):
                nifi = ""
            elif not isinstance(nifi, str):
                raise ValueError("nifi_flowfile_uuid must be a string")
            return {
                "ok": True,
                "object_version_id": version,
                "content_uri": uri,
                "sha256": digest,
                "nifi_flowfile_uuid": nifi,
            }
        raise ValueError(last_error)

    def fetch_document_content(
        self,
        *,
        content_uri: str,
        object_version_id: str,
        expected_sha256: str,
    ) -> bytes:
        key = validate_content_uri(content_uri)
        token = _gateway_token()
        query = urllib.parse.urlencode({"key": key, "version_id": object_version_id})
        url = f"{_gateway_base()}/v1/documents/content?{query}"
        status, raw = _http(
            "GET",
            url,
            headers={"Authorization": f"Bearer {token}"},
        )
        if status != 200:
            raise ValueError(f"CDF content HTTP {status}")
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected_sha256:
            raise ValueError("sha256_integrity_mismatch")
        return raw


def insert_entry_document_sql(row: dict[str, Any]) -> str:
    table = _document_table()
    cols = [
        "document_id",
        "event_id",
        "pack_id",
        "entry_type",
        "entry_id",
        "run_id",
        "direction",
        "doc_type",
        "mime_type",
        "content_uri",
        "object_version_id",
        "sha256",
        "byte_size",
        "ocr_confidence",
        "source_system",
        "created_by",
        "created_at",
        "metadata_json",
    ]
    values = [
        sql_quote(row["document_id"]),
        sql_quote(row["event_id"]),
        sql_quote(row["pack_id"]),
        sql_quote(row["entry_type"]),
        sql_quote(row["entry_id"]),
        sql_quote(row["run_id"]),
        sql_quote(row["direction"]),
        sql_quote(row["doc_type"]),
        sql_quote(row["mime_type"]),
        sql_quote(row["content_uri"]),
        sql_quote(row["object_version_id"]),
        sql_quote(row["sha256"]),
        str(int(row["byte_size"])),
        "NULL",
        sql_quote(row["source_system"]),
        sql_quote(row["created_by"]),
        "CURRENT_TIMESTAMP",
        sql_quote(row["metadata_json"]),
    ]
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(values)})"
    if ";" in sql:
        raise ValueError("SQL must be a single statement")
    return sql


def list_entry_documents_sql(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    direction: str = "",
    doc_type: str = "",
) -> str:
    table = _document_table()
    filters = [
        f"pack_id = {sql_quote(pack_id)}",
        f"entry_type = {sql_quote(entry_type)}",
        f"entry_id = {sql_quote(entry_id)}",
    ]
    if direction:
        filters.append(f"direction = {sql_quote(direction)}")
    if doc_type:
        filters.append(f"doc_type = {sql_quote(doc_type)}")
    inner_cols = ", ".join(_LIST_COLUMNS)
    sql = (
        f"SELECT {inner_cols} FROM ("
        f"SELECT {inner_cols}, ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY created_at DESC) AS rn "
        f"FROM {table} WHERE {' AND '.join(filters)}"
        f") docs WHERE rn = 1"
    )
    if ";" in sql:
        raise ValueError("SQL must be a single statement")
    return sql


def read_entry_document_sql(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    document_id: str,
) -> str:
    table = _document_table()
    sql = (
        "SELECT document_id, doc_type, mime_type, content_uri, object_version_id, sha256 "
        f"FROM {table} WHERE pack_id = {sql_quote(pack_id)} "
        f"AND entry_type = {sql_quote(entry_type)} "
        f"AND entry_id = {sql_quote(entry_id)} "
        f"AND document_id = {sql_quote(document_id)} "
        "ORDER BY created_at DESC LIMIT 1"
    )
    if ";" in sql:
        raise ValueError("SQL must be a single statement")
    return sql


def _execute_insert(sql: str) -> str | None:
    from entry_ops_mcp.trino_db import execute_dml

    result = execute_dml(sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return result
    return None


def _query(sql: str) -> list[dict[str, Any]]:
    from entry_ops_mcp.trino_db import query_rows

    return query_rows(sql)


def save_entry_document(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    run_id: str,
    artifact_type: str,
    content: str,
    *,
    user_requested: bool = False,
    sms_written: bool = False,
    playbook_required: bool = False,
    mime_type: str = "text/markdown",
) -> dict[str, Any]:
    try:
        pack_key = str(pack_id or "").strip()
        type_key = str(entry_type or "").strip()
        entry_id_str = _entry_id_str(entry_id)
        kind = str(artifact_type or "").strip().lower()
        text = content if isinstance(content, str) else ""
        mime = str(mime_type or "text/markdown").strip() or "text/markdown"
        if not pack_key or not type_key or not kind or not text.strip():
            raise ValueError("pack_id, entry_type, entry_id, artifact_type, and content are required")
        pack = _require_pack_entry(pack_key, type_key)
        allowed, max_bytes = _documents_policy(pack)
        if kind not in allowed:
            raise ValueError("artifact_type is not allowed")
        encoded = text.encode("utf-8")
        if len(encoded) > max_bytes:
            raise ValueError("content exceeds max_outbound_bytes")
        if kind == "letter" and not user_requested and not playbook_required:
            raise ValueError("letters are written only when the user asks")
        if kind == "sms" and not sms_written:
            raise ValueError("SMS is written only when sms_written is true")
        rid = validate_run_id(run_id)
        sha256 = hashlib.sha256(encoded).hexdigest()
        document_id = f"doc-{pack_key}-{entry_id_str}-{uuid4().hex[:8]}"
        event_id = f"evt-{uuid4().hex[:16]}"
        created_by = _created_by()
        pre_metadata = {
            "user_requested": bool(user_requested),
            "sms_written": bool(sms_written),
            "playbook_required": bool(playbook_required),
        }
    except (OSError, ValueError, FileNotFoundError) as exc:
        return _fail(str(exc))

    if _is_fixture(pack_key):
        return {
            "ok": True,
            "fixture": True,
            "mode": "fixture",
            "document_id": document_id,
            "event_id": event_id,
            "sha256": sha256,
            "byte_size": len(encoded),
        }

    if is_cdf_stub_mode():
        from entry_ops_mcp.stub_store import record_document

        content_uri = f"stub://{pack_key}/{type_key}/{entry_id_str}/{document_id}"
        metadata_json = json.dumps({**pre_metadata, "nifi_flowfile_uuid": ""})
        record = {
            "document_id": document_id,
            "event_id": event_id,
            "pack_id": pack_key,
            "entry_type": type_key,
            "entry_id": entry_id_str,
            "run_id": rid,
            "direction": "OUTBOUND",
            "doc_type": kind,
            "mime_type": mime,
            "content_uri": content_uri,
            "object_version_id": "stub-v1",
            "sha256": sha256,
            "byte_size": len(encoded),
            "ocr_confidence": None,
            "source_system": "entry-ops-mcp",
            "created_by": created_by,
            "created_at": "",
            "metadata_json": metadata_json,
            "content": text,
        }
        record_document(record)
        path = session_dir() / f"entry_{pack_key}_{entry_id_str}_{kind}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return {
            "ok": True,
            "stub": True,
            "document_id": document_id,
            "event_id": event_id,
            "content_uri": content_uri,
            "object_version_id": "stub-v1",
            "sha256": sha256,
            "byte_size": len(encoded),
            "document_recorded": True,
            "evidence_recorded": False,
        }

    if is_stub_mode():
        return _fail("live document store requires trino_stub_mode off")

    headers = {
        "X-Pack-Id": pack_key,
        "X-Entry-Type": type_key,
        "X-Entry-Id": entry_id_str,
        "X-Run-Id": rid,
        "X-Doc-Type": kind,
        "X-Document-Id": document_id,
        "X-Event-Id": event_id,
        "X-Content-SHA256": sha256,
        "X-Created-By": created_by,
        "X-Metadata-Json": json.dumps(pre_metadata),
    }
    try:
        published = CdfDocumentClient().publish_outbound_document(
            content=text,
            mime_type=mime,
            headers=headers,
            sha256=sha256,
        )
    except ValueError as exc:
        return _fail(str(exc), document_recorded=False, evidence_recorded=False)

    nifi = published.get("nifi_flowfile_uuid") or ""
    metadata_json = json.dumps({**pre_metadata, "nifi_flowfile_uuid": nifi})
    row = {
        "document_id": document_id,
        "event_id": event_id,
        "pack_id": pack_key,
        "entry_type": type_key,
        "entry_id": entry_id_str,
        "run_id": rid,
        "direction": "OUTBOUND",
        "doc_type": kind,
        "mime_type": mime,
        "content_uri": published["content_uri"],
        "object_version_id": published["object_version_id"],
        "sha256": sha256,
        "byte_size": len(encoded),
        "source_system": "entry-ops-mcp",
        "created_by": created_by,
        "metadata_json": metadata_json,
    }
    partial = {
        "document_id": document_id,
        "event_id": event_id,
        "content_uri": published["content_uri"],
        "object_version_id": published["object_version_id"],
        "sha256": sha256,
        "nifi_flowfile_uuid": nifi,
    }
    try:
        insert_error = _execute_insert(insert_entry_document_sql(row))
    except ValueError as exc:
        insert_error = str(exc)
    if insert_error:
        return _fail(
            insert_error,
            document_recorded=False,
            evidence_recorded=False,
            **partial,
        )

    receipt = {
        "document_id": document_id,
        "event_id": event_id,
        "pack_id": pack_key,
        "entry_type": type_key,
        "entry_id": entry_id_str,
        "doc_type": kind,
        "mime_type": mime,
        "object_version_id": published["object_version_id"],
        "sha256": sha256,
        "byte_size": len(encoded),
        "user_requested": bool(user_requested),
        "sms_written": bool(sms_written),
        "playbook_required": bool(playbook_required),
        "created_by": created_by,
        "nifi_flowfile_uuid": nifi,
    }
    try:
        evidence_raw = append_agent_audit_evidence(
            rid,
            json.dumps(
                {
                    "entry_id": entry_id_str,
                    "evidence_type": "OUTBOUND_ARTIFACT",
                    "content_format": "json",
                    "content_uri": published["content_uri"],
                    "content_text": json.dumps(receipt),
                }
            ),
            pack_key,
        )
        evidence = json.loads(evidence_raw)
    except (ValueError, json.JSONDecodeError) as exc:
        evidence = {"error": str(exc)}
    if not isinstance(evidence, dict) or evidence.get("ok") is not True:
        error = ""
        if isinstance(evidence, dict):
            error = str(evidence.get("error") or "agent_run_evidence insert failed")
        else:
            error = "agent_run_evidence insert failed"
        return _fail(
            error,
            document_recorded=True,
            evidence_recorded=False,
            **partial,
        )
    return {
        "ok": True,
        "document_id": document_id,
        "event_id": event_id,
        "content_uri": published["content_uri"],
        "object_version_id": published["object_version_id"],
        "sha256": sha256,
        "byte_size": len(encoded),
        "nifi_flowfile_uuid": nifi,
        "document_recorded": True,
        "evidence_recorded": True,
    }


def list_entry_documents(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    direction: str = "",
    doc_type: str = "",
) -> dict[str, Any]:
    try:
        pack_key = str(pack_id or "").strip()
        type_key = str(entry_type or "").strip()
        entry_id_str = _entry_id_str(entry_id)
        _require_pack_entry(pack_key, type_key)
        direction_key = str(direction or "").strip()
        doc_key = str(doc_type or "").strip()
        if direction_key and direction_key not in {"INBOUND", "OUTBOUND"}:
            raise ValueError("direction must be INBOUND or OUTBOUND")
    except (OSError, ValueError, FileNotFoundError) as exc:
        return _fail(str(exc))

    if _is_fixture(pack_key):
        return {"ok": True, "fixture": True, "mode": "fixture", "documents": []}
    if is_cdf_stub_mode():
        from entry_ops_mcp.stub_store import list_documents

        return {
            "ok": True,
            "stub": True,
            "documents": list_documents(pack_key, type_key, entry_id_str, direction_key, doc_key),
        }
    if is_stub_mode():
        return _fail("live document store requires trino_stub_mode off")
    try:
        rows = _query(
            list_entry_documents_sql(pack_key, type_key, entry_id_str, direction_key, doc_key)
        )
    except Exception as exc:
        return _fail(str(exc))
    documents = [{column: row.get(column) for column in _LIST_COLUMNS} for row in rows]
    return {"ok": True, "documents": documents}


def _mime_readable(mime_type: str) -> bool:
    mime = str(mime_type or "").strip().lower()
    return mime.startswith(_READ_MIME_PREFIXES) or mime in _READ_MIME_EXACT


def read_entry_document(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    document_id: str,
    max_chars: int = 20000,
) -> dict[str, Any]:
    try:
        pack_key = str(pack_id or "").strip()
        type_key = str(entry_type or "").strip()
        entry_id_str = _entry_id_str(entry_id)
        doc_id = str(document_id or "").strip()
        _require_pack_entry(pack_key, type_key)
        if not doc_id:
            raise ValueError("document_id is required")
        if int(max_chars) <= 0:
            raise ValueError("max_chars must be positive")
        limit = min(int(max_chars), 50000)
    except (OSError, ValueError, FileNotFoundError, TypeError) as exc:
        return _fail(str(exc))

    if is_cdf_stub_mode():
        from entry_ops_mcp.stub_store import get_document

        record = get_document(pack_key, type_key, entry_id_str, doc_id)
        if record is None:
            return _fail("document_not_found")
        content = str(record.get("content") or "")
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if digest != record.get("sha256"):
            return _fail("sha256_integrity_mismatch")
        truncated = len(content) > limit
        return {
            "ok": True,
            "document_id": doc_id,
            "doc_type": record.get("doc_type"),
            "mime_type": record.get("mime_type"),
            "object_version_id": record.get("object_version_id"),
            "sha256": record.get("sha256"),
            "truncated": truncated,
            "untrusted_document_data": True,
            "content": content[:limit],
        }

    if is_stub_mode():
        return _fail("live document store requires trino_stub_mode off")

    try:
        rows = _query(read_entry_document_sql(pack_key, type_key, entry_id_str, doc_id))
    except Exception as exc:
        return _fail(str(exc))
    if not rows:
        return _fail("document_not_found")
    row = rows[0]
    mime = str(row.get("mime_type") or "")
    if not _mime_readable(mime):
        return _fail("unsupported mime type")
    try:
        raw = CdfDocumentClient().fetch_document_content(
            content_uri=str(row.get("content_uri") or ""),
            object_version_id=str(row.get("object_version_id") or ""),
            expected_sha256=str(row.get("sha256") or ""),
        )
        content = raw.decode("utf-8")
    except ValueError as exc:
        return _fail(str(exc))
    except UnicodeDecodeError:
        return _fail("unsupported mime type")
    truncated = len(content) > limit
    return {
        "ok": True,
        "document_id": doc_id,
        "doc_type": row.get("doc_type"),
        "mime_type": mime,
        "object_version_id": row.get("object_version_id"),
        "sha256": row.get("sha256"),
        "truncated": truncated,
        "untrusted_document_data": True,
        "content": content[:limit],
    }
