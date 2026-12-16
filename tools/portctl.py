#!/usr/bin/env python3
"""portctl：唯讀 JSON 登記表與離線政策判定。"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path

ENTRY_KINDS = {"listen"}
ENTRY_STATUSES = {"active", "retired", "reserved"}
MAX_PORT = 65535
GUARD_ALLOW, GUARD_DENY, GUARD_ERROR = 0, 3, 2
MAX_BYTES = 1_048_576
SECTIONS = ("ranges", "forbidden", "exceptions", "ports")


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError
        obj[key] = value
    return obj


def reject_number(_):
    raise ValueError


def load_registry(path: Path) -> dict:
    """逐層拒絕符號連結。只從同一個一般檔描述符讀取有限長度。"""
    if os.name != "posix" or not path.name or ".." in path.parts:
        raise OSError
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    parent = os.open(path.anchor or ".", flags | os.O_DIRECTORY)
    try:
        for part in path.parts[bool(path.anchor):-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
            os.close(parent)
            parent = child
        info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise OSError
        fd = os.open(path.name, flags | os.O_NOCTTY, dir_fd=parent)
    finally:
        os.close(parent)
    with os.fdopen(fd, "rb") as handle:
        current = os.fstat(fd)
        if not stat.S_ISREG(current.st_mode) or not os.path.samestat(info, current):
            raise OSError
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OSError
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_float=reject_number, parse_constant=reject_number)


def within(child: str, parent: str) -> bool:
    """只比對已驗證的識別字串，不查詢檔案系統。"""
    if not child or not parent:
        return False
    base = parent.rstrip("/")
    if not base:
        return False
    return child == base or child.startswith(base + "/")


def registry_path_ok(raw: object) -> bool:
    if not isinstance(raw, str) or not raw.strip():
        return False
    if not raw.startswith("/") or "\\" in raw or not raw.isprintable():
        return False
    parts = raw[1:].split("/")
    return len(parts) >= 2 and all(
        part and part == part.strip() and part not in {".", ".."} for part in parts
    )


def valid_port(value: int) -> bool:
    return type(value) is int and 1 <= value <= MAX_PORT


def valid_text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def validate_registry(registry: dict) -> list[str]:
    if not isinstance(registry, dict) or registry.keys() - set(SECTIONS):
        return ["E_SCHEMA root"]
    for key in ("ranges", "forbidden", "exceptions", "ports"):
        if not isinstance(registry.get(key), list):
            return [f"E_ARRAY {key}"]
    if registry["exceptions"]:
        return ["E_UNSUPPORTED exceptions"]
    occupied = set()
    for idx, entry in enumerate(registry.get("ports") or []):
        where = f"ports[{idx}]"
        if not isinstance(entry, dict):
            return [f"E_OBJECT {where}"]
        if entry.keys() - {"port", "kind", "status", "owner", "project_path", "note"}:
            return [f"E_FIELD {where}"]
        port = entry.get("port")
        if not valid_port(port):
            return [f"E_PORT {where}.port"]
        if port in occupied:
            return [f"E_DUPLICATE {where}.port"]
        occupied.add(port)
        for key, choices in (("kind", ENTRY_KINDS), ("status", ENTRY_STATUSES)):
            if not isinstance(entry.get(key), str) or entry[key] not in choices:
                return [f"E_ENUM {where}.{key}"]
        if not valid_text(entry.get("owner")):
            return [f"E_TEXT {where}.owner"]
        if "note" in entry and not isinstance(entry["note"], str):
            return [f"E_TEXT {where}.note"]
        if not registry_path_ok(entry.get("project_path")):
            return [f"E_PATH {where}.project_path"]
    keys = set()
    spans = []
    for idx, item in enumerate(registry.get("ranges") or []):
        where = f"ranges[{idx}]"
        if not isinstance(item, dict) or item.keys() != {"key", "start", "end", "entry_kind"}:
            return [f"E_SCHEMA {where}"]
        key = item["key"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", key):
            return [f"E_KEY {where}.key"]
        if key in keys:
            return [f"E_DUPLICATE {where}.key"]
        keys.add(key)
        if item["entry_kind"] != "listen":
            return [f"E_ENUM {where}.entry_kind"]
        lo, hi = item["start"], item["end"]
        if not valid_port(lo) or not valid_port(hi) or lo > hi:
            return [f"E_RANGE {where}"]
        spans.append((lo, hi, idx))
    spans.sort()
    for previous, current in zip(spans, spans[1:]):
        if previous[1] >= current[0]:
            return [f"E_CONFLICT ranges[{current[2]}]"]
    banned = set()
    for idx, item in enumerate(registry.get("forbidden") or []):
        where = f"forbidden[{idx}]"
        if not isinstance(item, dict) or item.keys() - {"port", "reason"}:
            return [f"E_SCHEMA {where}"]
        if "reason" in item and not valid_text(item["reason"]):
            return [f"E_TEXT {where}.reason"]
        port = item.get("port")
        if not valid_port(port):
            return [f"E_PORT {where}.port"]
        if port in occupied:
            return [f"E_CONFLICT {where}.port"]
        if port in banned:
            return [f"E_DUPLICATE {where}.port"]
        banned.add(port)
    return []


def live_entries(registry: dict) -> list[dict]:
    return [e for e in registry.get("ports") or [] if e.get("status") in {"active", "reserved"}]


def forbidden_ports(registry: dict) -> set[int]:
    return {int(item["port"]) for item in registry.get("forbidden") or [] if isinstance(item.get("port"), int)}


def range_of(registry: dict, port: int) -> dict | None:
    return next((r for r in registry.get("ranges") or []
                 if isinstance(r.get("start"), int) and isinstance(r.get("end"), int) and r["start"] <= port <= r["end"]), None)


def deepest_project(registry: dict, target: str) -> str | None:
    """優先採用最深的有效或保留專案邊界。"""
    best = ""
    for entry in live_entries(registry):
        raw = entry.get("project_path")
        if not raw:
            continue
        candidate = raw
        if within(target, candidate) and len(candidate) > len(best):
            best = candidate
    return best or None


def guard_port(registry: dict, port: int, path: str) -> dict:
    port_range = range_of(registry, port)
    result = {"port": port, "verdict": "deny", "reason": "unregistered", "availability": "unknown"}
    entries = [e for e in registry.get("ports") or [] if e.get("port") == port]
    live = [e for e in entries if e.get("status") in {"active", "reserved"}]
    retired = [e for e in entries if e.get("status") == "retired"]

    if port in forbidden_ports(registry):
        result.update(reason="forbidden")
    elif retired:
        result.update(reason="retired")
    elif live:
        entry = live[0]
        if entry["status"] == "reserved":
            result.update(reason="reserved")
        elif entry["project_path"] == deepest_project(registry, path):
            result.update(verdict="allow", reason="registered")
        else:
            result.update(reason="different_project")
    elif port_range:
        result.update(reason="unregistered_in_range")
    return result


def format_guard_text(result: dict) -> str:
    line = f"policy={result['verdict']} port={result['port']} reason={result['reason']}"
    return line + " availability=unknown\n"


def render_markdown(registry: dict) -> str:
    entries = registry.get("ports") or []
    lines = [
        "# Port policy", "", "availability=unknown",
    ]
    lines += ["", "## 區段政策", "", "| 範圍 |", "| --- |"]
    for item in registry.get("ranges") or []:
        lines.append(f"| {item['start']}–{item['end']} |")
    forbidden = registry.get("forbidden") or []
    if forbidden:
        lines += ["", "禁用 " + "、".join(str(p) for p in sorted(forbidden_ports(registry)))]

    def sort_key(e: dict) -> int:
        return e["port"]

    fixed = [e for e in entries if e.get("status") == "active"]
    lines += ["", "## 已登記", ""]
    for e in sorted(fixed, key=sort_key):
        lines.append(f"- {e['port']}")
    reserved = [e for e in entries if e.get("status") == "reserved"]
    lines += ["", "## 保留", ""]
    for e in sorted(reserved, key=sort_key):
        lines.append(f"- {e['port']}")
    retired = [e for e in entries if e.get("status") == "retired"]
    lines += ["", "## 已除役", ""]
    for e in sorted(retired, key=sort_key):
        lines.append(f"- {e['port']}")
    return "\n".join(lines) + "\n"


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return GUARD_ERROR


def run(argv: list[str]) -> int:
    if argv in (["--help"], ["-h"]):
        print("portctl --registry FILE (check | render | guard PORT --path /group/project [--json])")
        return 0
    if len(argv) < 3 or argv[0] != "--registry" or not argv[1] or argv[1].startswith("-"):
        return fail("E_USAGE")
    registry_path = Path(argv[1])
    if argv[2] == "guard":
        if len(argv) not in (6, 7) or argv[4] != "--path" or argv[6:] not in ([], ["--json"]):
            return fail("E_USAGE")
        raw_port, raw_path = argv[3], argv[5]
        if not re.fullmatch(r"[1-9][0-9]{0,4}", raw_port, re.ASCII) or not 1 <= int(raw_port) <= MAX_PORT:
            return fail("E_PORT argument")
        port = int(raw_port)
        if not registry_path_ok(raw_path):
            return fail("E_PATH argument")
    elif argv[2:] not in (["check"], ["render"]):
        return fail("E_USAGE")
    try:
        registry = load_registry(registry_path)
    except OSError:
        return fail("E_FILE")
    except (ValueError, RecursionError, OverflowError):
        return fail("E_JSON")
    errors = validate_registry(registry)
    if errors:
        return fail(errors[0])
    if argv[2] == "check":
        print(f"valid ports={len(registry['ports'])} availability=unknown")
        return 0
    if argv[2] == "render":
        sys.stdout.write(render_markdown(registry))
        return 0
    result = guard_port(registry, port, raw_path)
    if argv[6:]:
        print(json.dumps(result, ensure_ascii=False))
    else:
        sys.stdout.write(format_guard_text(result))
    return GUARD_ALLOW if result["verdict"] == "allow" else GUARD_DENY


def main(argv: list[str] | None = None) -> int:
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except Exception:
        return fail("E_INTERNAL")


if __name__ == "__main__":
    sys.exit(main())
