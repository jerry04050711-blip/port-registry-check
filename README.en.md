# portctl — Offline Port Registry & Policy Checker (本機埠號政策離線檢查工具)

**Language / 語言**: [繁體中文](README.md) | English

A read-only CLI built exclusively on the Python standard library for validating a single explicitly specified JSON port registry, rendering a redacted Markdown policy summary, and checking project path identifiers against port policies offline. It performs no network or host scanning, opens no sockets, probes no live ports, writes no files, and contains no private configuration.

> **Output Language Note**: Section headings emitted by `render` (`區段政策`, `已登記`, `保留`, `已除役`, `禁用`) are currently in Traditional Chinese; `check`, `guard`, and error codes use ASCII identifiers.

## Purpose and Scope

- **Supported Commands**:
  - `check`: Validates registry schema, field types, port ranges, range overlaps, and forbidden-port conflicts.
  - `render`: Prints a redacted Markdown policy summary to stdout (ranges, forbidden, active, reserved, and retired ports).
  - `guard PORT --path /group/project [--json]`: Evaluates static policy for a port and project identifier path, returning `allow` or `deny` with a machine-readable reason.
- **Out of Scope**:
  - **Static policy does not indicate live port availability**: Successful `check` and `render` outputs, as well as `guard` allow/deny results, explicitly include `availability=unknown` (`"availability": "unknown"` in JSON; `--help`, `-h`, and error outputs omit this field). The tool never probes sockets or inspects running processes and **cannot determine** whether a port is actually free or bindable on the host.
  - No default registry path, no auto-discovery, no `~` home expansion, and no external references (`exceptions` must be empty).
  - No caller authentication, no filesystem inspection of project paths, no network I/O, no service management, and no file mutation.

## Compatibility

- **Verified Environment**: macOS with Python 3.15.2.
- **Requirements**: A POSIX operating system supporting directory file descriptors (`dir_fd`) and `O_NOFOLLOW`, plus Python 3 standard library only (zero third-party dependencies).
- **Untested**: Other operating systems (including Windows and Linux) and other Python versions have not been tested.

## Project Structure

```text
port-registry-check/
├── tools/
│   └── portctl.py          # Read-only Python standard-library CLI
├── tests/
│   └── test_portctl.py     # Offline unit tests using synthetic fixtures
├── example.json            # Synthetic sample registry
├── README.md               # Traditional Chinese documentation
├── README.en.md            # English documentation
└── LICENSE                 # MIT License
```

## Installation and Quick Start

No installation or third-party packages are required. Extract the source into a trusted local directory and invoke `python3` directly (`-ISB` is recommended to isolate the environment and skip bytecode cache writes).

### CLI Syntax

```sh
python3 -ISB tools/portctl.py --help
python3 -ISB tools/portctl.py --registry FILE check
python3 -ISB tools/portctl.py --registry FILE render
python3 -ISB tools/portctl.py --registry FILE guard PORT --path /group/project [--json]
```

- Only `--help` or `-h` may be passed standalone.
- Arguments must follow the exact order above. Omitting `--registry`, passing a filename starting with `-`, or adding unknown flags returns `E_USAGE` (exit code `2`).

### Synthetic Examples and Expected Output

The following commands run against the bundled synthetic fixture [example.json](example.json) (synthetic offline data only, unrelated to any real environment):

```sh
# 1. Validate the registry schema and constraints
python3 -ISB tools/portctl.py --registry example.json check

# 2. Render a redacted Markdown policy summary
python3 -ISB tools/portctl.py --registry example.json render

# 3. Check an active port under a matching project subpath (JSON output)
python3 -ISB tools/portctl.py --registry example.json guard 46000 --path /sample/Alpha/sub --json

# 4. Check a forbidden port (plain text output)
python3 -ISB tools/portctl.py --registry example.json guard 46004 --path /sample/Alpha
```

Expected stdout and exit codes:

1. `check` (exit code `0`):
   ```text
   valid ports=3 availability=unknown
   ```
2. `render` (exit code `0`):
   ```markdown
   # Port policy

   availability=unknown

   ## 區段政策

   | 範圍 |
   | --- |
   | 46000–46004 |

   禁用 46004

   ## 已登記

   - 46000

   ## 保留

   - 46001

   ## 已除役

   - 46002
   ```
3. `guard 46000 --path /sample/Alpha/sub --json` (exit code `0`):
   ```json
   {"port": 46000, "verdict": "allow", "reason": "registered", "availability": "unknown"}
   ```
4. `guard 46004 --path /sample/Alpha` (exit code `3`):
   ```text
   policy=deny port=46004 reason=forbidden availability=unknown
   ```

## Registry Format and Policy Evaluation

### File and JSON Constraints

- Must be a trusted local regular file, maximum size `1 MiB` (1,048,576 bytes), UTF-8 without BOM.
- `--registry` path must not contain symlinks or `..`, and `~` is not expanded. Using a relative path inside a dedicated directory is recommended.
- Duplicate JSON keys, floating-point numbers, and non-finite constants (`NaN`, `Infinity`) are rejected.
- The root JSON object must contain only the following four required arrays, and entries reject unknown fields:
  - `ranges`: Unique `key` (lowercase letter followed by lowercase alphanumerics, `_`, or `-`, length 1–40), integer `start` and `end` (`1 <= start <= end <= 65535`), and `entry_kind` fixed to `"listen"`. Closed intervals must not overlap. Ranges only classify unregistered ports and do not restrict where registered ports reside.
  - `ports`: Unique integer `port` (`1`–`65535`, booleans rejected), `kind` fixed to `"listen"`, `status` (`"active"`, `"reserved"`, or `"retired"`), non-empty printable `owner` and `project_path`, and optional string `note`.
  - `forbidden`: Unique integer `port`, optional non-empty printable `reason`. Overlapping any port in `ports` rejects the entire registry.
  - `exceptions`: Must be an empty array `[]` (external references and exceptions are unsupported).

### Path Matching and Verdicts

- `project_path` and `--path` are case-sensitive, literal synthetic absolute paths with at least two segments (e.g., `/sample/Alpha`). Empty segments, leading/trailing whitespace, backslashes, non-printable characters, `.`, and `..` are rejected. The filesystem is never queried.
- `PORT` on the command line must be an ASCII decimal integer (`1`–`65535`) with no leading zeros.
- When `--path` matches an `active` or `reserved` entry's `project_path` or a subpath beneath it, the **deepest** matching boundary wins. Only an `active` port belonging to that deepest boundary returns `allow` (`reason=registered`).
- All other cases return `deny` (exit code `3`) with one of these reasons:
  - `forbidden`: Port is listed in `forbidden`
  - `retired`: Port status is `retired`
  - `reserved`: Port status is `reserved`
  - `different_project`: Port is `active` under a different project boundary
  - `unregistered_in_range`: Port is unregistered but falls inside a defined `ranges` interval
  - `unregistered`: Port is unregistered and outside all defined `ranges`

### Exit Codes

| Exit Code | Meaning |
| --- | --- |
| `0` | `--help`/`-h` printed, `check`/`render` succeeded, or `guard` policy allowed |
| `2` | Argument, file, JSON, schema, or internal error. Writes only a fixed error code and structural location to `stderr` (e.g., `E_PORT ports[0].port`), with empty `stdout` even when `--json` is set |
| `3` | `guard` policy denied |

## Running Offline Tests

The test suite creates synthetic registries and path boundary fixtures (including symlinks and an unopened FIFO) inside an isolated temporary directory and preserves them for inspection:

```sh
umask 077
D="$(mktemp -d)" && D="$(cd "$D" && pwd -P)" || exit 1
PY="$(command -v python3)"
env -i HOME="$D" TMPDIR="$D" XDG_CACHE_HOME="$D" "$PY" -ISB tests/test_portctl.py -v
env -i HOME="$D" TMPDIR="$D" XDG_CACHE_HOME="$D" "$PY" -ISB -O tests/test_portctl.py -v
```

## Security Notes and Limitations

- **No Private Configuration or Secrets**: No private project list or host identifiers are bundled or loaded. Never place passwords, tokens, or credentials in CLI arguments or registry fields (`note`, `reason`), as shell history may retain command lines.
- **Redacted Error Output**: Errors emit only fixed codes and structural field locations without echoing raw input values. However, `render` and `check` still print port numbers, ranges, and counts—review before sharing output.
- **Filesystem Boundaries**: Run only inside directories you control. While `load_registry` guards against symlinks (`O_NOFOLLOW`) and open-time swaps (`samestat`), it does not guarantee detection of hard links, remote mounts (NFS/SMB), or concurrent external writes.
- **Static Policy Only**: Does not verify caller identity or live port availability.

## Troubleshooting

| Error Code (`stderr`) | Likely Cause | Suggested Action |
| --- | --- | --- |
| `E_USAGE` | Missing `--registry`, wrong argument order, or unsupported flags | Match the exact syntax shown by `--help` |
| `E_FILE` | Missing file, non-regular file, > 1 MiB, symlink or `..` in path, or non-POSIX OS | Use a local regular file with no symlinks or `..` |
| `E_JSON` | Invalid UTF-8, broken JSON, duplicate keys, floats, or `NaN`/`Infinity` | Fix JSON syntax and use unique keys with integer values only |
| `E_SCHEMA` / `E_ARRAY` / `E_OBJECT` / `E_FIELD` | Missing required root arrays, wrong types, or unexpected fields | Keep only `ranges`, `forbidden`, `exceptions`, `ports` and documented fields |
| `E_PORT` / `E_PATH` / `E_KEY` / `E_RANGE` / `E_ENUM` / `E_TEXT` | Out-of-range or boolean port, invalid path segments, reversed range, or invalid key | Inspect and fix the field location printed after the error code |
| `E_DUPLICATE` / `E_CONFLICT` | Duplicate ports/range keys, overlapping ranges, or `forbidden` colliding with `ports` | Remove duplicate or conflicting entries and re-run `check` |
| `E_UNSUPPORTED exceptions` | Non-empty `exceptions` array | Set `"exceptions": []` |
| `E_INTERNAL` | Unexpected internal exception during execution (exit code `2`; verified statically from source, not fault-injected) | Check your Python environment and input file, then retry; when reporting an issue, reproduce with a minimal synthetic fixture and never share raw private registry data |

## License

This project is licensed under the [MIT License](LICENSE). Retain the copyright and license notice in any copies or modifications.
