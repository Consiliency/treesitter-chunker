"""Persistent cache records for incremental Boundary IR extraction."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from chunker.call_resolution.facts import fact_version, valid_scope_facts

from .types import (
    BOUNDARY_CACHE_KEY_FIELDS,
    BOUNDARY_CACHE_KEY_PREFIX,
    BOUNDARY_CACHE_VERSION,
    BOUNDARY_IR_SCHEMA_VERSION,
)


def _valid_call_fact(fact: object) -> bool:
    if not isinstance(fact, dict):
        return False
    required_strings = ("id", "from", "file", "type", "reference", "call_kind")
    if not all(
        isinstance(fact.get(key), str) and bool(fact[key]) for key in required_strings
    ):
        return False
    if fact["type"] != "calls":
        return False
    call_id = str(fact["id"])
    if not (
        call_id.startswith("call:")
        and len(call_id) == 45
        and all(char in "0123456789abcdef" for char in call_id[5:])
    ):
        return False
    location = fact.get("location")
    if not isinstance(location, dict) or not all(
        type(location.get(key)) is int
        for key in ("byte_start", "byte_end", "start_line", "end_line")
    ):
        return False
    if not all(
        type(fact.get(key)) is int for key in ("callee_byte_start", "callee_byte_end")
    ):
        return False
    if not (
        0 <= location["byte_start"] < location["byte_end"]
        and location["byte_start"]
        <= fact["callee_byte_start"]
        < fact["callee_byte_end"]
        <= location["byte_end"]
        and 1 <= location["start_line"] <= location["end_line"]
    ):
        return False
    seed = "|".join(
        str(value)
        for value in (
            fact["from"],
            fact["file"],
            location["byte_start"],
            location["byte_end"],
            fact["callee_byte_start"],
            fact["callee_byte_end"],
            fact["reference"],
            "calls",
        )
    )
    return call_id == "call:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()


def _valid_symbol_facts(symbol_facts: object) -> bool:
    if not isinstance(symbol_facts, dict):
        return False
    call_facts = symbol_facts.get("call_facts")
    if not isinstance(call_facts, list) or not all(
        _valid_call_fact(fact) for fact in call_facts
    ):
        return False
    symbols, owners = symbol_facts.get("symbol_lookup"), symbol_facts.get("call_owners")
    if not isinstance(symbols, dict) or not isinstance(owners, dict):
        return False
    if type(symbol_facts.get("source_bytes")) is not int:
        return False
    return all(
        fact["from"] in symbols or fact["from"] in owners for fact in call_facts
    ) and all(
        isinstance(owner, dict)
        and owner.get("file") == symbol_facts.get("path")
        and owner.get("language") == symbol_facts.get("language")
        for owner in owners.values()
    )


def _owners_have_nodes(symbol_facts: dict[str, Any], node_records: object) -> bool:
    """Say whether the graph and the nodes of a file fit together."""
    if not isinstance(node_records, list):
        return False
    nodes = {node.get("id") for node in node_records if isinstance(node, dict)}
    return all(owner in nodes for owner in symbol_facts["call_owners"])


def _valid_call_resolution_facts(
    key_payload: object, symbol_facts: dict[str, Any]
) -> bool:
    """Check the scope version against the key's language, even in name mode."""
    if not isinstance(key_payload, dict):
        return False
    language = key_payload.get("language")
    if language is not None and not isinstance(language, str):
        return False
    if language != symbol_facts.get("language") or key_payload.get(
        "path"
    ) != symbol_facts.get("path"):
        return False
    scope = symbol_facts.get("scope_facts")
    if not valid_scope_facts(scope, language) or not isinstance(scope, dict):
        return False
    return (
        key_payload.get("call_resolution_version") == fact_version(language)
        and scope["includes_bare_calls"] is ("call_resolution" in key_payload)
        and scope["collected_through_symlink"]
        is key_payload.get("call_resolution_symlink", False)
    )


def _base_key_fields(payload: dict[str, Any]) -> dict[str, Any]:
    fields = {field: payload.get(field) for field in BOUNDARY_CACHE_KEY_FIELDS}
    if "physical_row_version" in payload:
        fields["physical_row_version"] = payload["physical_row_version"]
    for field_name in (
        "call_resolution",
        "call_resolution_version",
        "call_resolution_symlink",
        "postgres_record_version",
        "include_dirs",
    ):
        if field_name in payload:
            fields[field_name] = payload[field_name]
    return fields


def build_boundary_cache_key(payload: dict[str, Any]) -> str:
    """Build a deterministic Boundary IR cache key from frozen fields."""
    key_payload = _base_key_fields(payload)
    encoded = json.dumps(
        key_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return BOUNDARY_CACHE_KEY_PREFIX + hashlib.sha256(encoded).hexdigest()


def _record_filename(cache_key: str) -> str:
    return cache_key.replace(":", "_") + ".json"


# Raise this when the same version of Chunker gives the same file another record, and
# the cache key stays the same. 1: boundary.syntax_error. 2: the node of the file.
# 3: ``o.h`` as the text of ``o.template h<int>(1)``. 4: files with deeply nested code.
_RECORD_VERSION = 4


@dataclass
class BoundaryCacheRecord:
    path: str
    content_hash: str
    cache_key: str
    key_payload: dict[str, Any]
    file_record: dict[str, Any]
    node_records: list[dict[str, Any]]
    symbol_facts: dict[str, Any]
    diagnostics: list[dict[str, Any]]
    dependency_summary: dict[str, Any]
    schema_version: str = BOUNDARY_IR_SCHEMA_VERSION
    cache_version: str = BOUNDARY_CACHE_VERSION

    def to_json(self) -> dict[str, Any]:
        return {
            "cache_key": self.cache_key,
            "cache_version": self.cache_version,
            "content_hash": self.content_hash,
            "dependency_summary": self.dependency_summary,
            "diagnostics": self.diagnostics,
            "file_record": self.file_record,
            "key_payload": self.key_payload,
            "node_records": self.node_records,
            "path": self.path,
            "record_version": _RECORD_VERSION,
            "schema_version": self.schema_version,
            "symbol_facts": self.symbol_facts,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "BoundaryCacheRecord":
        if data.get("cache_version") != BOUNDARY_CACHE_VERSION:
            msg = "Boundary cache record version mismatch"
            raise ValueError(msg)
        if data.get("record_version") != _RECORD_VERSION:
            msg = "Boundary cache record content version mismatch"
            raise ValueError(msg)
        if data.get("schema_version") != BOUNDARY_IR_SCHEMA_VERSION:
            msg = "Boundary cache record schema mismatch"
            raise ValueError(msg)
        cache_key = data.get("cache_key")
        if not isinstance(cache_key, str) or not cache_key.startswith(
            BOUNDARY_CACHE_KEY_PREFIX
        ):
            msg = "Boundary cache record key prefix mismatch"
            raise ValueError(msg)
        required = (
            "path",
            "content_hash",
            "cache_key",
            "key_payload",
            "file_record",
            "node_records",
            "symbol_facts",
            "diagnostics",
            "dependency_summary",
        )
        missing = [key for key in required if key not in data]
        if missing:
            msg = f"Boundary cache record missing fields: {', '.join(missing)}"
            raise ValueError(msg)
        if not _valid_symbol_facts(data["symbol_facts"]) or not _owners_have_nodes(
            data["symbol_facts"], data["node_records"]
        ):
            msg = "Boundary cache record has malformed call facts"
            raise ValueError(msg)
        if data["path"] != data["symbol_facts"].get(
            "path"
        ) or not _valid_call_resolution_facts(
            data["key_payload"], data["symbol_facts"]
        ):
            msg = "Boundary cache record has missing or malformed scope facts"
            raise ValueError(msg)
        return cls(
            path=str(data["path"]),
            content_hash=str(data["content_hash"]),
            cache_key=cache_key,
            key_payload=dict(data["key_payload"]),
            file_record=dict(data["file_record"]),
            node_records=list(data["node_records"]),
            symbol_facts=dict(data["symbol_facts"]),
            diagnostics=list(data["diagnostics"]),
            dependency_summary=dict(data["dependency_summary"]),
            schema_version=str(data["schema_version"]),
            cache_version=str(data["cache_version"]),
        )


@dataclass
class BoundaryCacheIndex:
    records: dict[str, str] = field(default_factory=dict)
    content_hashes: dict[str, str] = field(default_factory=dict)
    cache_version: str = BOUNDARY_CACHE_VERSION
    schema_version: str = BOUNDARY_IR_SCHEMA_VERSION

    def to_json(self) -> dict[str, Any]:
        return {
            "cache_version": self.cache_version,
            "content_hashes": self.content_hashes,
            "records": self.records,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "BoundaryCacheIndex":
        if data.get("cache_version") != BOUNDARY_CACHE_VERSION:
            return cls()
        if data.get("schema_version") != BOUNDARY_IR_SCHEMA_VERSION:
            return cls()
        return cls(
            records={str(k): str(v) for k, v in dict(data.get("records", {})).items()},
            content_hashes={
                str(k): str(v) for k, v in dict(data.get("content_hashes", {})).items()
            },
        )


def load_cache_index(cache_dir: Path) -> BoundaryCacheIndex:
    try:
        data = json.loads((cache_dir / "index.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return BoundaryCacheIndex()
        return BoundaryCacheIndex.from_json(data)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return BoundaryCacheIndex()


def save_cache_index(cache_dir: Path, index: BoundaryCacheIndex) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(cache_dir / "index.json", index.to_json())


def load_cache_record(cache_dir: Path, cache_key: str) -> BoundaryCacheRecord | None:
    try:
        data = json.loads(
            (cache_dir / _record_filename(cache_key)).read_text(encoding="utf-8")
        )
        if not isinstance(data, dict):
            return None
        record = BoundaryCacheRecord.from_json(data)
        if record.cache_key != cache_key:
            return None
        return record
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None


def save_cache_record(cache_dir: Path, record: BoundaryCacheRecord) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(cache_dir / _record_filename(record.cache_key), record.to_json())


def prune_cache_record(cache_dir: Path, cache_key: str) -> None:
    try:
        (cache_dir / _record_filename(cache_key)).unlink()
    except FileNotFoundError:
        pass


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(
        json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(path)
