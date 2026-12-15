#!/usr/bin/env python3
"""Read-only OKF v0.1/v0.2 -> v0.3 bundle migration readiness scanner.

Uses Python 3 stdlib only (optionally leverages PyYAML if installed for full
nested YAML 1.2-aligned parsing including duplicate-key detection, with a clean
stdlib fallback). Never modifies any files.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

CORE_KEYS = {
    "type",
    "title",
    "description",
    "resource",
    "tags",
    "sources",
    "usage_window",
    "generated",
    "verified",
    "status",
    "superseded_by",
    "stale_after",
    "runtime",
    "parameters",
    "computation",
    "executor",
    "attester",
}
VALID_STATUSES = {"draft", "stable", "deprecated"}
URI_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATETIME_OFFSET_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$"
)
DATETIME_NO_OFFSET_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?$"
)
# OKF §7: <producer>/<version> OR lowercase <scheme>:<opaque id> (id may contain spaces, open-knowledge-format#22)
ACTOR_RE = re.compile(r"^([^\s/:]+/\S+|[a-z][a-z0-9+.-]*:\S.*)$")
ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


class DuplicateKeyError(Exception):
    """Raised when a YAML mapping contains duplicate keys (forbidden by OKF §4)."""

    def __init__(self, key: Any, line: int) -> None:
        super().__init__(f"duplicate YAML key {key!r} at frontmatter line {line}")
        self.key = key
        self.line = line


if yaml is not None:

    class _OKFLoader(yaml.SafeLoader):
        """SafeLoader that preserves timestamps as raw text and rejects duplicate keys."""

        def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
            seen: set[Any] = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=deep)
                if key in seen:
                    raise DuplicateKeyError(key, key_node.start_mark.line + 1)
                seen.add(key)
            return super().construct_mapping(node, deep=deep)

    _OKFLoader.yaml_implicit_resolvers = {
        ch: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:timestamp"]
        for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
else:
    _OKFLoader = None  # type: ignore


def is_blank(value: Any) -> bool:
    """OKF §11.2: null, empty string, and empty list are equivalent to an absent key."""
    return value is None or value == "" or value == []


def is_valid_actor(val: Any) -> bool:
    """Validate actor string against OKF §7 (<producer>/<version> or <scheme>:<id>)."""
    if not isinstance(val, str):
        return False
    return bool(ACTOR_RE.match(val.strip()))


def split_frontmatter(text: str) -> tuple[str | None, str]:
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    if not lines or lines[0].rstrip("\r") != "---":
        return None, text
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") == "---":
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1 :])
    return None, text


def parse_yaml_fallback(raw: str) -> dict[str, Any]:
    """Minimal fallback parser when PyYAML is unavailable."""
    data: dict[str, Any] = {}
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] not in (" ", "\t") and ":" in line:
            k, v = line.split(":", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def parse_frontmatter(raw: str) -> tuple[dict[str, Any] | None, str | None]:
    if yaml is not None and _OKFLoader is not None:
        try:
            parsed = yaml.load(raw, Loader=_OKFLoader)
        except DuplicateKeyError as exc:
            return None, str(exc)
        except Exception as exc:  # noqa: BLE001
            return None, f"YAML parse error: {exc}"
        if parsed is None:
            return {}, None
        if not isinstance(parsed, dict):
            return None, "Frontmatter is not a YAML mapping"
        return parsed, None
    return parse_yaml_fallback(raw), None


def parse_timestamp(val: Any) -> tuple[dt.datetime | None, str | None]:
    if is_blank(val):
        return None, None
    if isinstance(val, dt.datetime):
        if val.tzinfo is None:
            return None, "naive datetime without UTC offset"
        return val.astimezone(dt.timezone.utc), None
    if isinstance(val, dt.date):
        return dt.datetime(val.year, val.month, val.day, tzinfo=dt.timezone.utc), None
    s = str(val).strip()
    if DATE_ONLY_RE.match(s):
        try:
            d = dt.date.fromisoformat(s)
            return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc), None
        except ValueError:
            return None, f"invalid date: {s}"
    if DATETIME_OFFSET_RE.match(s):
        try:
            norm = s.upper().replace("Z", "+00:00").replace(" ", "T")
            return dt.datetime.fromisoformat(norm).astimezone(dt.timezone.utc), None
        except ValueError:
            return None, f"invalid date-time: {s}"
    if DATETIME_NO_OFFSET_RE.match(s):
        return None, f"date-time missing UTC offset: {s}"
    return None, f"unparseable timestamp: {s}"


def check_path_field(
    bundle_root: Path,
    file_path: Path,
    field_name: str,
    value: Any,
    findings: list[dict[str, str]],
) -> None:
    if not isinstance(value, str):
        return
    v = value.strip()
    if not v or URI_SCHEME_RE.match(v) or v.startswith("/"):
        return
    # Skip obvious scope descriptors containing spaces (e.g. "all queries in project X")
    if field_name.startswith("sources[") and " " in v:
        return
    rel_candidate = (file_path.parent / v).resolve()
    root_candidate = (bundle_root / v).resolve()
    try:
        root_candidate.relative_to(bundle_root.resolve())
        in_bundle = True
    except ValueError:
        in_bundle = False
    if not rel_candidate.exists() and in_bundle and root_candidate.exists():
        findings.append(
            {
                "severity": "P0",
                "rule": "B1/bare-path-field",
                "file": str(file_path.relative_to(bundle_root)),
                "detail": (
                    f"{field_name}: '{v}' does not resolve relative to file directory "
                    f"but exists at bundle root '/{v}'. Prefix with '/' or rewrite relative."
                ),
            }
        )


def check_log_date_headings(rel: str, body: str, findings: list[dict[str, str]]) -> None:
    """OKF §9: log.md date headings MUST use ISO 8601 YYYY-MM-DD form."""
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in body.splitlines():
        fm = FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        hm = ATX_HEADING_RE.match(line)
        if not hm or len(hm.group(1)) != 2:
            continue
        heading_text = hm.group(2).strip()
        if not DATE_ONLY_RE.match(heading_text):
            findings.append(
                {
                    "severity": "P1",
                    "rule": "S9/invalid-log-date-heading",
                    "file": rel,
                    "detail": f"log.md date heading '## {heading_text}' does not use ISO 8601 YYYY-MM-DD form (§9).",
                }
            )
            continue
        try:
            dt.date.fromisoformat(heading_text)
        except ValueError:
            findings.append(
                {
                    "severity": "P1",
                    "rule": "S9/invalid-log-date-heading",
                    "file": rel,
                    "detail": f"log.md date heading '## {heading_text}' is not a valid calendar date (§9).",
                }
            )


def find_computation_section(body: str) -> tuple[bool, bool]:
    """Locate the first ATX heading named 'Computation' and report (found, has_fenced_code).

    Per OKF §10.3, the section runs until the next heading of the same or higher level.
    """
    lines = body.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    comp_level: int | None = None
    has_fence = False

    for line in lines:
        fm = FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                if comp_level is not None:
                    has_fence = True
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        hm = ATX_HEADING_RE.match(line)
        if not hm:
            continue
        level = len(hm.group(1))
        title = hm.group(2).strip()
        if comp_level is None:
            if title == "Computation":
                comp_level = level
        elif level <= comp_level:
            break

    return comp_level is not None, has_fence


def scan_bundle(bundle_root: Path) -> dict[str, Any]:
    bundle_root = bundle_root.resolve()
    findings: list[dict[str, str]] = []
    stats = {
        "concepts": 0,
        "non_concept_md": 0,
        "assets": 0,
        "declared_version": None,
        "parser": "pyyaml-okf" if yaml is not None else "stdlib-fallback",
    }

    root_index = bundle_root / "index.md"
    if not root_index.exists():
        findings.append(
            {
                "severity": "P2",
                "rule": "A2/missing-root-index",
                "file": "index.md",
                "detail": "Bundle root has no index.md; v0.3 recommends root index.md with okf_version, title, description.",
            }
        )
    else:
        fm_raw, _ = split_frontmatter(root_index.read_text(encoding="utf-8", errors="replace"))
        if fm_raw is None:
            findings.append(
                {
                    "severity": "P2",
                    "rule": "A2/root-index-no-metadata",
                    "file": "index.md",
                    "detail": 'Root index.md has no frontmatter; add okf_version: "0.3", title, and description.',
                }
            )
        else:
            fm, err = parse_frontmatter(fm_raw)
            if err or fm is None:
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "YAML/root-index-parse",
                        "file": "index.md",
                        "detail": err or "Invalid frontmatter",
                    }
                )
            else:
                ver = fm.get("okf_version")
                stats["declared_version"] = str(ver) if ver is not None else None
                if ver is not None and not isinstance(ver, str):
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "YAML/unquoted-version",
                            "file": "index.md",
                            "detail": f'okf_version is parsed as {type(ver).__name__} ({ver}); quote as "0.3".',
                        }
                    )
                if str(ver) != "0.3":
                    findings.append(
                        {
                            "severity": "P2",
                            "rule": "A2/version-bump",
                            "file": "index.md",
                            "detail": f'okf_version is {ver!r}; bump to "0.3" after migration.',
                        }
                    )
                missing_meta = [k for k in ("title", "description") if is_blank(fm.get(k))]
                if missing_meta:
                    findings.append(
                        {
                            "severity": "P2",
                            "rule": "A2/root-metadata",
                            "file": "index.md",
                            "detail": f"Root index.md missing recommended v0.3 bundle metadata: {', '.join(missing_meta)}.",
                        }
                    )

    for dirpath, dirnames, filenames in os.walk(bundle_root):
        # §3.2: dot-directories are not part of the bundle
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = Path(dirpath) / fname
            rel = str(fpath.relative_to(bundle_root))
            if fpath.is_symlink():
                try:
                    fpath.resolve().relative_to(bundle_root)
                except ValueError:
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S3.2/escaping-symlink",
                            "file": rel,
                            "detail": "Symlink points outside bundle root; v0.3 consumers MUST NOT follow it.",
                        }
                    )
                    continue

            if not fname.endswith(".md"):
                stats["assets"] += 1
                continue

            text = fpath.read_text(encoding="utf-8", errors="replace")
            fm_raw, body = split_frontmatter(text)

            if fname == "index.md":
                if fpath != root_index and fm_raw is not None:
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S8/subdir-index-frontmatter",
                            "file": rel,
                            "detail": "Subdirectory index.md contains frontmatter; v0.3 permits frontmatter only on root index.md.",
                        }
                    )
                continue

            if fname == "log.md":
                if fm_raw is not None:
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S9/log-frontmatter",
                            "file": rel,
                            "detail": "log.md contains frontmatter; v0.3 specifies log.md has no frontmatter.",
                        }
                    )
                check_log_date_headings(rel, body, findings)
                continue

            if fm_raw is None:
                stats["non_concept_md"] += 1
                findings.append(
                    {
                        "severity": "P2",
                        "rule": "S3.2/non-concept-md",
                        "file": rel,
                        "detail": "Markdown file has no frontmatter (not a concept in v0.3; consumers skip it).",
                    }
                )
                continue

            fm, err = parse_frontmatter(fm_raw)
            if err or fm is None:
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "YAML/parse-error",
                        "file": rel,
                        "detail": err or "Invalid frontmatter",
                    }
                )
                continue

            if is_blank(fm.get("type")):
                stats["non_concept_md"] += 1
                findings.append(
                    {
                        "severity": "P2",
                        "rule": "S3.2/missing-type",
                        "file": rel,
                        "detail": "Frontmatter has no non-empty 'type' (not a concept in v0.3; consumers skip it).",
                    }
                )
                continue

            stats["concepts"] += 1

            # Legacy v0.1 markers
            if "timestamp" in fm and "generated" not in fm:
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "v0.1/timestamp",
                        "file": rel,
                        "detail": "Uses v0.1 'timestamp' instead of 'generated: { by, at }'.",
                    }
                )
            if re.search(r"^#+\s+Citations\b", body, flags=re.MULTILINE):
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "v0.1/citations-heading",
                        "file": rel,
                        "detail": "Body contains v0.1 '# Citations' section; migrate to frontmatter 'sources' + footnotes.",
                    }
                )

            # B1: Bare path fields
            for key in ("resource", "computation", "superseded_by"):
                check_path_field(bundle_root, fpath, key, fm.get(key), findings)
            for nested in ("executor", "attester"):
                obj = fm.get(nested)
                if isinstance(obj, dict):
                    check_path_field(
                        bundle_root, fpath, f"{nested}.resource", obj.get("resource"), findings
                    )
            sources = fm.get("sources")
            if isinstance(sources, dict):
                sources = [sources]
            if isinstance(sources, list):
                for idx, src in enumerate(sources):
                    if isinstance(src, dict):
                        check_path_field(
                            bundle_root,
                            fpath,
                            f"sources[{idx}].resource",
                            src.get("resource"),
                            findings,
                        )
                        author = src.get("author")
                        if not is_blank(author) and not is_valid_actor(author):
                            findings.append(
                                {
                                    "severity": "P1",
                                    "rule": "S7/invalid-actor",
                                    "file": rel,
                                    "detail": f"sources[{idx}].author {author!r} does not match <producer>/<version> or <scheme>:<id> (§7).",
                                }
                            )
                        _, lm_err = parse_timestamp(src.get("last_modified"))
                        if lm_err:
                            findings.append(
                                {
                                    "severity": "P1",
                                    "rule": "S5/timestamp",
                                    "file": rel,
                                    "detail": f"sources[{idx}].last_modified: {lm_err}",
                                }
                            )

            # B2: Current-only verification & actor convention (§5.2, §5.3, §7)
            gen = fm.get("generated")
            gen_at = None
            if isinstance(gen, dict):
                gen_by = gen.get("by")
                if not is_blank(gen_by) and not is_valid_actor(gen_by):
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S7/invalid-actor",
                            "file": rel,
                            "detail": f"generated.by {gen_by!r} does not match <producer>/<version> or <scheme>:<id> (§7).",
                        }
                    )
                gen_at, gen_err = parse_timestamp(gen.get("at"))
                if gen_err:
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S5/timestamp",
                            "file": rel,
                            "detail": f"generated.at: {gen_err}",
                        }
                    )

            ver_raw = fm.get("verified")
            if not is_blank(ver_raw):
                ver_list = (
                    [ver_raw]
                    if isinstance(ver_raw, dict)
                    else (ver_raw if isinstance(ver_raw, list) else [ver_raw])
                )
                valid_events = 0
                any_current = False
                had_human = False
                had_current_human = False
                for idx, ev in enumerate(ver_list):
                    if not isinstance(ev, dict):
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S5.2/verified-incomplete",
                                "file": rel,
                                "detail": f"verified[{idx}] is {type(ev).__name__}, expected {{ by, at }} mapping; v0.3 consumers ignore it.",
                            }
                        )
                        continue
                    by = ev.get("by")
                    at_raw = ev.get("at")
                    if is_blank(by) or is_blank(at_raw):
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S5.2/verified-incomplete",
                                "file": rel,
                                "detail": f"verified[{idx}] missing required 'by' or 'at'; v0.3 consumers ignore it.",
                            }
                        )
                        continue
                    ev_at, ev_err = parse_timestamp(at_raw)
                    if ev_err:
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S5/timestamp",
                                "file": rel,
                                "detail": f"verified[{idx}].at: {ev_err}",
                            }
                        )
                        continue
                    by_str = str(by).strip()
                    if not is_valid_actor(by_str):
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S7/invalid-actor",
                                "file": rel,
                                "detail": f"verified[{idx}].by {by_str!r} does not match <producer>/<version> or <scheme>:<id> (§7).",
                            }
                        )
                    valid_events += 1
                    if by_str.startswith("team:"):
                        findings.append(
                            {
                                "severity": "P0",
                                "rule": "S7/team-verifier",
                                "file": rel,
                                "detail": f"verified[{idx}].by is '{by_str}'; v0.3 classifies team: as machine-confirmed, not human-reviewed.",
                            }
                        )
                    is_human = by_str.startswith("human:")
                    if is_human:
                        had_human = True
                    is_current = gen_at is None or (ev_at is not None and ev_at >= gen_at)
                    if is_current:
                        any_current = True
                        if is_human:
                            had_current_human = True
                if valid_events > 0 and (not any_current or (had_human and not had_current_human)):
                    findings.append(
                        {
                            "severity": "P0",
                            "rule": "B2/trust-downgrade",
                            "file": rel,
                            "detail": "Verification predates generated.at (I204); trust tier will downgrade under v0.3.",
                        }
                    )

            # Scalar tags with commas (§11.2)
            tags = fm.get("tags")
            if isinstance(tags, str) and "," in tags:
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "S11.2/scalar-comma-tags",
                        "file": rel,
                        "detail": f"tags is a scalar string with commas ({tags!r}); v0.3 consumers MUST NOT split on commas. Convert to YAML list.",
                    }
                )

            # Status & stale_after (§5.4, §5.5)
            status = fm.get("status")
            if isinstance(status, str) and status and status not in VALID_STATUSES:
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "S5.4/unknown-status",
                        "file": rel,
                        "detail": f"Unknown status '{status}'; v0.3 excludes non-stable values from current-knowledge filters.",
                    }
                )
            if status == "deprecated" and is_blank(fm.get("superseded_by")):
                findings.append(
                    {
                        "severity": "P2",
                        "rule": "A1/deprecated-no-superseded-by",
                        "file": rel,
                        "detail": "Deprecated concept has no 'superseded_by'; add if a replacement exists.",
                    }
                )
            sup = fm.get("superseded_by")
            if not is_blank(sup):
                if status != "deprecated":
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S5.4/superseded-by-non-deprecated",
                            "file": rel,
                            "detail": f"'superseded_by' is set on status={status or 'stable'!r}; §5.4 defines it only for status: deprecated (check for custom key collision).",
                        }
                    )
                if not isinstance(sup, str):
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S5.4/superseded-by-shape",
                            "file": rel,
                            "detail": f"'superseded_by' is {type(sup).__name__}; §5.4 expects a single path or URI string.",
                        }
                    )
                else:
                    s_val = sup.strip()
                    looks_like_path = (
                        bool(URI_SCHEME_RE.match(s_val))
                        or s_val.startswith("/")
                        or "/" in s_val
                        or s_val.endswith(".md")
                    )
                    if not looks_like_path:
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S5.4/superseded-by-shape",
                                "file": rel,
                                "detail": f"'superseded_by' ({s_val!r}) does not look like a §6.2 path or URI (possible custom key collision; use an x-* key if storing an ID).",
                            }
                        )

            _, sa_err = parse_timestamp(fm.get("stale_after"))
            if sa_err:
                findings.append(
                    {
                        "severity": "P1",
                        "rule": "S5.5/unparseable-stale-after",
                        "file": rel,
                        "detail": f"stale_after: {sa_err} (v0.3 MUST NOT treat as fresh).",
                    }
                )

            # Attested Computation checks (§10)
            if fm.get("type") == "Attested Computation":
                if is_blank(fm.get("runtime")):
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": "S10.2/missing-runtime",
                            "file": rel,
                            "detail": "Attested Computation is missing required 'runtime' (§10.2).",
                        }
                    )

                params = fm.get("parameters")
                if not is_blank(params):
                    if isinstance(params, dict):
                        if "name" in params and "type" in params:
                            params = [params]
                        else:
                            findings.append(
                                {
                                    "severity": "P1",
                                    "rule": "S10.2/parameters-not-list",
                                    "file": rel,
                                    "detail": "parameters is a YAML mapping rather than a list of { name, type, required? } entries (§10.2).",
                                }
                            )
                            params = []
                    elif not isinstance(params, list):
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S10.2/parameters-not-list",
                                "file": rel,
                                "detail": f"parameters is {type(params).__name__}, expected list of {{ name, type }} entries (§10.2).",
                            }
                        )
                        params = []
                    for idx, p in enumerate(params):
                        if not isinstance(p, dict) or is_blank(p.get("name")) or is_blank(p.get("type")):
                            findings.append(
                                {
                                    "severity": "P1",
                                    "rule": "S10.2/parameter-incomplete",
                                    "file": rel,
                                    "detail": f"parameters[{idx}] missing required 'name' or 'type' (§10.2).",
                                }
                            )

                for role in ("executor", "attester"):
                    val = fm.get(role)
                    if is_blank(val):
                        continue
                    if not isinstance(val, dict):
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": f"S10.2/{role}-not-mapping",
                                "file": rel,
                                "detail": f"{role} is {type(val).__name__} ({val!r}); v0.3 expects a mapping with 'resource' (§10.2).",
                            }
                        )
                    elif is_blank(val.get("resource")):
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": f"S10.2/{role}-missing-resource",
                                "file": rel,
                                "detail": f"{role} mapping is missing 'resource' path (§10.2).",
                            }
                        )

                if is_blank(fm.get("computation")):
                    found_heading, has_fence = find_computation_section(body)
                    if not found_heading:
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S10.3/missing-computation",
                                "file": rel,
                                "detail": "No 'computation' path field and no ATX 'Computation' heading in body; concept is not attestable (§10.3).",
                            }
                        )
                    elif not has_fence:
                        findings.append(
                            {
                                "severity": "P1",
                                "rule": "S10.3/un-fenced-computation",
                                "file": rel,
                                "detail": "# Computation section has no fenced code block (indented blocks are not located in v0.3, §10.3).",
                            }
                        )

            # Unprefixed custom extension keys (§4.1)
            custom_unprefixed = sorted(
                k for k in fm.keys() if k not in CORE_KEYS and not str(k).startswith("x-") and k != "timestamp"
            )
            if custom_unprefixed:
                findings.append(
                    {
                        "severity": "P2",
                        "rule": "A3/unprefixed-extension-keys",
                        "file": rel,
                        "detail": f"Unprefixed custom keys ({', '.join(custom_unprefixed)}); legal in v0.3, but only 'x-*' keys have a collision guarantee.",
                    }
                )

    counts = {
        "P0": sum(1 for f in findings if f["severity"] == "P0"),
        "P1": sum(1 for f in findings if f["severity"] == "P1"),
        "P2": sum(1 for f in findings if f["severity"] == "P2"),
    }
    return {
        "bundle": str(bundle_root),
        "stats": stats,
        "counts": counts,
        "findings": findings,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["stats"]
    c = report["counts"]
    lines = [
        f"# OKF v0.3 Bundle Migration Assessment: `{Path(report['bundle']).name}`",
        "",
        f"- **Declared version:** `{s['declared_version']}`",
        f"- **Concepts:** {s['concepts']} · **Non-concept `.md`:** {s['non_concept_md']} · **Assets:** {s['assets']} · **Parser:** `{s['parser']}`",
        f"- **Findings:** P0 (Breaking): **{c['P0']}** · P1 (Conformance/Safety): **{c['P1']}** · P2 (Additive/Hygiene): **{c['P2']}**",
        "",
    ]
    if not report["findings"]:
        lines.append("No migration findings detected.")
        return "\n".join(lines)
    lines.extend(
        [
            "| Severity | Rule | File | Detail |",
            "| :--- | :--- | :--- | :--- |",
        ]
    )
    for f in report["findings"]:
        lines.append(f"| {f['severity']} | `{f['rule']}` | `{f['file']}` | {f['detail']} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Assess an OKF bundle for v0.3 migration readiness.")
    parser.add_argument("bundle", type=Path, help="Path to the OKF bundle root directory")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Alias for --fail-on p0 (exit 1 if any P0 breaking findings exist)",
    )
    parser.add_argument(
        "--fail-on",
        choices=("p0", "p1"),
        default=None,
        help="Exit 1 if findings at or above the given severity exist (p0, or p1 for p0+p1)",
    )
    args = parser.parse_args()

    if not args.bundle.is_dir():
        print(f"Error: {args.bundle} is not a directory", file=sys.stderr)
        return 2

    report = scan_bundle(args.bundle)
    if args.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown(report))

    gate = args.fail_on or ("p0" if args.strict else None)
    if gate == "p0" and report["counts"]["P0"] > 0:
        return 1
    if gate == "p1" and (report["counts"]["P0"] > 0 or report["counts"]["P1"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
