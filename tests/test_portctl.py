"""測試只在指定的暫存目錄建立合成登記表，保留供核對。"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("tool_portctl", PROJECT_DIR / "tools" / "portctl.py")
if _spec is None or _spec.loader is None:
    raise ImportError("missing module")
portctl = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = portctl
_spec.loader.exec_module(portctl)


GROUP = "/sample/Alpha"
MARKER = "canaryline"


def entry(port: int, owner: str, path: Path | str | None, **extra) -> dict:
    item = {
        "port": port,
        "kind": extra.pop("kind", "listen"),
        "owner": owner,
        "project_path": str(path) if path else None,
        "status": extra.pop("status", "active"),
        "note": extra.pop("note", ""),
    }
    item.update(extra)
    return item


def registry(ports=(), *, exceptions=(), forbidden=(), ranges=None) -> dict:
    return {
        "ranges": ranges if ranges is not None else [
            {"key": "demo", "start": 46000, "end": 46004, "entry_kind": "listen"}
        ],
        "forbidden": list(forbidden),
        "exceptions": list(exceptions),
        "ports": list(ports),
    }


class GuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reg_dir = Path(tempfile.mkdtemp(dir=os.environ["TMPDIR"]))
        self.reg_path = self.reg_dir / (MARKER + ".json")
        self.other = "/sample/Beta"
        self.serial = 0

    def save(self, reg: dict) -> None:
        self.serial += 1
        self.reg_path = self.reg_dir / f"{MARKER}-{self.serial}.json"
        with self.reg_path.open("x", encoding="utf-8") as handle:
            json.dump(reg, handle)

    def cli(self, *args, code=0):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            result = portctl.main(list(args))
        self.assertEqual(result, code)
        for stream in (buf, err):
            self.assertNotIn(MARKER, stream.getvalue())
            self.assertNotIn("Traceback", stream.getvalue())
        if code == 2:
            self.assertEqual(buf.getvalue(), "")
            self.assertRegex(err.getvalue(), r"^E_[A-Z]+( [a-z0-9._\[\]]+)?\n$")
            self.assertNotIn("E_INTERNAL", err.getvalue())
            return err.getvalue().strip()
        self.assertEqual(err.getvalue(), "")
        self.assertIn("unknown", buf.getvalue())
        return buf.getvalue()

    def guard(self, reg: dict | None, port, path, *, expected=0) -> str:
        if reg is not None:
            self.save(reg)
        out = self.cli("--registry", str(self.reg_path), "guard", str(port), "--path", str(path), "--json",
                       code=expected)
        if expected == 2:
            return out
        row = json.loads(out)
        self.assertEqual(set(row), {"port", "verdict", "reason", "availability"})
        self.assertEqual(row["availability"], "unknown")
        self.assertEqual(row["verdict"], "allow" if expected == 0 else "deny")
        self.assertEqual(row["port"], port)
        return row["reason"]

    def invalid(self, data, error):
        self.save(data)
        for args in (("check",), ("render",), ("guard", "1", "--path", GROUP, "--json")):
            actual = self.cli("--registry", str(self.reg_path), *args, code=2)
            self.assertEqual(actual.split()[0], error)

    def test_owner_project_path_allows_including_subdir(self) -> None:
        reg = registry([entry(46000, "A", GROUP)])
        self.assertEqual(self.guard(reg, 46000, GROUP), "registered")
        self.assertEqual(self.guard(None, 46000, GROUP + "/sub/dir"), "registered")

    def test_path_boundary_sibling_with_same_prefix_is_denied(self) -> None:
        for path in (GROUP + "-test", GROUP.lower(), self.other):
            self.assertEqual(self.guard(registry([entry(1, "A", GROUP)]), 1, path, expected=3),
                             "different_project")

    def test_deepest_boundary(self):
        reg = registry([entry(1, "A", GROUP), entry(2, "B", GROUP + "/sub")])
        self.guard(reg, 1, GROUP + "/sub", expected=3)
        self.guard(None, 2, GROUP + "/sub/x")

    def test_forbidden_without_entries(self) -> None:
        self.assertEqual(self.guard(registry(forbidden=[{"port": 65535}]), 65535, GROUP, expected=3),
                         "forbidden")

    def test_deny_without_probe(self):
        reg = registry([entry(1, "A", GROUP, status="reserved"), entry(2, "B", GROUP, status="retired")])
        for n, reason in ((1, "reserved"), (2, "retired"), (46004, "unregistered_in_range"),
                          (65535, "unregistered")):
            self.assertEqual(self.guard(reg, n, GROUP, expected=3), reason)

    def test_inclusive_limits(self):
        for n in (1, 65535):
            self.guard(registry([entry(n, "A", GROUP)]), n, GROUP)

    def test_invalid_port_exit_2(self) -> None:
        self.save(registry())
        for bad in ("abc", "0", "65536", "-1", "80.5", "", "01", " 1", "１", MARKER):
            self.assertEqual(self.guard(None, bad, GROUP, expected=2), "E_PORT argument")

    def test_broken_registry_exit_2(self) -> None:
        for i, value in enumerate((b"{", b"\xff", b"NaN", b"Infinity", b"1.0", b"[" * 5000,
                                   b'{"ports":[],"ports":[]}', b'{"a":{"x":1,"x":1}}',
                                   b"9" * 5000)):
            path = self.reg_dir / f"{MARKER}-{i}.json"
            with path.open("xb") as handle:
                handle.write(value)
            self.assertEqual(self.cli("--registry", str(path), "check", code=2), "E_JSON")

    def test_file_boundary(self):
        self.save(registry())
        link = self.reg_dir / "link"
        link.symlink_to(self.reg_path)
        parent = self.reg_dir / "parent"
        parent.symlink_to(self.reg_dir)
        pipe = self.reg_dir / "pipe"
        os.mkfifo(pipe, 0o600)
        large = self.reg_dir / "large"
        with large.open("xb") as handle:
            handle.write(b" " * (portctl.MAX_BYTES + 1))
        for path in (link, parent / self.reg_path.name, pipe, large, self.reg_dir,
                     self.reg_dir / MARKER, self.reg_dir / ".." / self.reg_dir.name / self.reg_path.name):
            self.assertEqual(self.cli("--registry", str(path), "check", code=2), "E_FILE")

    def test_explicit_only(self):
        for args in ((), ("check",), ("--registry", "", "check"), ("--registry", MARKER, "status"),
                     ("--registry", MARKER, "check", "--root", MARKER), (MARKER, "--help"),
                     ("--registry", MARKER, "guard", "1", "--path", GROUP, "--runtime")):
            self.assertEqual(self.cli(*args, code=2), "E_USAGE")
        for key in ("extra_roots", "$ref", MARKER):
            self.invalid({**registry(), key: [MARKER]}, "E_SCHEMA")
        self.invalid(registry(exceptions=[{}]), "E_UNSUPPORTED")
        self.invalid(registry([entry(1, "A", GROUP, evidence_refs=[MARKER])]), "E_FIELD")

    def test_malformed_registry_shapes_exit_2(self) -> None:
        self.invalid([], "E_SCHEMA")
        self.invalid({}, "E_ARRAY")
        for key in ("ranges", "ports", "forbidden", "exceptions"):
            for value in (1, "", None, {}, True):
                self.invalid({**registry(), key: value}, "E_ARRAY")
        self.invalid(registry(["x"]), "E_OBJECT")
        self.invalid(registry(ranges=[[]]), "E_SCHEMA")
        self.invalid(registry(forbidden=[1]), "E_SCHEMA")
        for key, error in (("owner", "E_TEXT"), ("note", "E_TEXT"), ("status", "E_ENUM"),
                           ("kind", "E_ENUM"), ("project_path", "E_PATH")):
            self.invalid(registry([{**entry(1, "A", GROUP), key: []}]), error)

    def test_bool_port_entry_is_invalid(self) -> None:
        for value in (True, False, -1, 0, 65536, "1", None, {}):
            self.invalid(registry([entry(value, "A", GROUP)]), "E_PORT")
            self.invalid(registry(forbidden=[{"port": value}]), "E_PORT")
            for key in ("start", "end"):
                self.invalid(registry(ranges=[{**registry()["ranges"][0], key: value}]), "E_RANGE")

    def test_ranges_and_duplicates(self):
        row = registry()["ranges"][0]
        for value in ("", "x y", 1, [], "x/" + MARKER):
            self.invalid(registry(ranges=[dict(row, key=value)]), "E_KEY")
        self.invalid(registry(ranges=[dict(row, entry_kind={})]), "E_ENUM")
        self.invalid(registry(ranges=[dict(row, end=1)]), "E_RANGE")
        self.invalid(registry(ranges=[row, row]), "E_DUPLICATE")
        self.invalid(registry(ranges=[dict(row, start=row["end"], key="b"), row]), "E_CONFLICT")
        self.invalid(registry([entry(1, "A", GROUP), entry(1, "B", self.other)]), "E_DUPLICATE")
        self.invalid(registry(forbidden=[{"port": 2}] * 2), "E_DUPLICATE")
        self.invalid(registry([entry(1, "A", GROUP)], forbidden=[{"port": 1}]), "E_CONFLICT")

    def test_project_path_validation(self):
        for bad in ("", "/", "/one", "~", "rel", GROUP + "/..", GROUP + "/.", "//x/y",
                    "/x//y", "/x/y/", "/x/ y", "/x/\\y", "/x/\n", "/x/\x00", "/x/\ud800"):
            self.invalid(registry([entry(1, "A", bad)]), "E_PATH")
            self.assertEqual(self.guard(None, 1, bad, expected=2), "E_PATH argument")

    def test_same_line_and_no_mutation(self):
        project = "/sample/" + MARKER
        row = dict(registry()["ranges"][0], key=MARKER)
        for label in ("token", "password", "Authorization"):
            value = label + "=Bearer " + MARKER
            reg = registry([entry(46000, MARKER, project, note=value)],
                           forbidden=[{"port": 1, "reason": value}], ranges=[row])
            self.save(reg)
            before = self.reg_path.read_bytes()
            files = set(self.reg_dir.iterdir())
            self.guard(None, 46000, project)
            self.guard(None, 1, project, expected=3)
            for args in (("check",), ("render",), ("guard", "46000", "--path", project)):
                self.cli("--registry", str(self.reg_path), *args)
            self.assertEqual(before, self.reg_path.read_bytes())
            self.assertEqual(files, set(self.reg_dir.iterdir()))
            reg["ports"][0]["kind"] = value
            self.invalid(reg, "E_ENUM")


if __name__ == "__main__":
    unittest.main()
