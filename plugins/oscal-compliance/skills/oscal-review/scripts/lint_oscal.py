#!/usr/bin/env python3
"""Zero-dependency structural pre-flight linter for NIST OSCAL JSON/YAML files.

Performs fast deterministic checks on OSCAL documents without requiring Java or
third-party packages (optional PyYAML enables YAML inputs). Pair with NIST's
`oscal-cli`, IBM's `compliance-trestle`, or `go-oscal` for full Metaschema and
JSON Schema validation.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

OSCAL_ROOT_MODELS = {
    "catalog",
    "profile",
    "mapping-collection",
    "component-definition",
    "system-security-plan",
    "assessment-plan",
    "assessment-results",
    "plan-of-action-and-milestones",
}

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)
# RFC 3339 date-time requiring explicit timezone offset (Z or +/-HH:MM)
RFC3339_TZ_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$"
)
OSCAL_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
# Canonical OSCAL SP 800-53 lowercase control-id shape (e.g. ac-3, ia-2.1, sc-8.1)
CONTROL_ID_RE = re.compile(r"^[a-z]{2,4}-[0-9]+(?:\.[0-9]+)?$")
PLACEHOLDER_RE = re.compile(r"^(?:tbd|todo|placeholder|n/a|none|compliant|handled by cloud)\.?$", re.I)

EXTERNAL_TOOLS = [
    ("oscal-cli", "NIST reference CLI (Java 11+) — full Metaschema validation & conversion"),
    ("trestle", "IBM/OSCAL Compass compliance-trestle (Python) — GitOps & Pydantic validation"),
    ("go-oscal", "Defense Unicorns go-oscal (Go) — fast JSON Schema validation"),
    ("lula", "Defense Unicorns lula (Go) — automated control validation & AR generation"),
    ("check-jsonschema", "Python JSON Schema validator (for official NIST JSON Schemas)"),
    ("java", "Java runtime (required for oscal-cli)"),
    ("go", "Go toolchain (for go-oscal / lula)"),
]


@dataclass
class Finding:
    severity: str  # P0, P1, P2
    rule: str
    file: str
    path: str
    message: str


def check_tools() -> dict[str, dict[str, Any]]:
    """Probe PATH for external OSCAL linters and runtimes."""
    results: dict[str, dict[str, Any]] = {}
    for cmd, desc in EXTERNAL_TOOLS:
        resolved = shutil.which(cmd)
        results[cmd] = {
            "installed": resolved is not None,
            "path": resolved or "",
            "description": desc,
        }
    return results


def load_oscal_file(filepath: Path) -> tuple[Any | None, str | None]:
    """Load JSON or YAML OSCAL document."""
    suffix = filepath.suffix.lower()
    text = filepath.read_text(encoding="utf-8")
    if suffix == ".json":
        try:
            return json.loads(text), None
        except json.JSONDecodeError as exc:
            return None, f"Invalid JSON: {exc}"
    if suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError:
            return None, "PyYAML is not installed; install pyyaml or convert to JSON to lint YAML OSCAL files."
        try:
            return yaml.safe_load(text), None
        except Exception as exc:
            return None, f"Invalid YAML: {exc}"
    return None, f"Unsupported file extension {suffix!r} (expected .json, .yaml, or .yml; use oscal-cli for .xml)."


def collect_uuids(
    node: Any,
    jpath: str,
    defined: dict[str, list[str]],
    findings: list[Finding],
    file_str: str,
) -> None:
    """Recursively collect every object-level `uuid` field and validate format."""
    if isinstance(node, dict):
        if "uuid" in node:
            val = node["uuid"]
            if not isinstance(val, str) or not UUID_RE.match(val):
                findings.append(
                    Finding("P0", "P0-3", file_str, f"{jpath}.uuid", f"Invalid RFC 4122 UUID: {val!r}")
                )
            else:
                defined.setdefault(val.lower(), []).append(f"{jpath}.uuid")
        for k, v in node.items():
            collect_uuids(v, f"{jpath}.{k}" if jpath else k, defined, findings, file_str)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            collect_uuids(item, f"{jpath}[{idx}]", defined, findings, file_str)


def walk_refs_and_paths(
    node: Any,
    jpath: str,
    *,
    file_str: str,
    findings: list[Finding],
    defined_parties: set[str],
    defined_roles: set[str],
    defined_components: set[str],
    defined_resources: set[str],
    repo_root: Path | None,
) -> None:
    """Validate internal cross-references, custom prop namespaces, and optional repo file paths."""
    if isinstance(node, dict):
        # Check responsible-roles references
        if "role-id" in node and isinstance(node["role-id"], str):
            rid = node["role-id"]
            if defined_roles and rid not in defined_roles and not jpath.endswith(".roles") and ".roles[" not in jpath:
                findings.append(
                    Finding(
                        "P0",
                        "P0-5",
                        file_str,
                        f"{jpath}.role-id",
                        f"Referenced role-id {rid!r} is not declared in metadata.roles.",
                    )
                )
        if "party-uuids" in node and isinstance(node["party-uuids"], list):
            for idx, pu in enumerate(node["party-uuids"]):
                if not isinstance(pu, str) or not UUID_RE.match(pu):
                    findings.append(
                        Finding("P0", "P0-3", file_str, f"{jpath}.party-uuids[{idx}]", f"Invalid party UUID: {pu!r}")
                    )
                elif defined_parties and pu.lower() not in defined_parties:
                    findings.append(
                        Finding(
                            "P0",
                            "P0-5",
                            file_str,
                            f"{jpath}.party-uuids[{idx}]",
                            f"Referenced party-uuid {pu!r} is not declared in metadata.parties.",
                        )
                    )
        if "component-uuid" in node and isinstance(node["component-uuid"], str):
            cu = node["component-uuid"]
            if not UUID_RE.match(cu):
                findings.append(
                    Finding("P0", "P0-3", file_str, f"{jpath}.component-uuid", f"Invalid component UUID: {cu!r}")
                )
            elif defined_components and cu.lower() not in defined_components:
                findings.append(
                    Finding(
                        "P0",
                        "P0-5",
                        file_str,
                        f"{jpath}.component-uuid",
                        f"Referenced component-uuid {cu!r} is not defined in document components.",
                    )
                )

        # Check internal #uuid hrefs and optional repo-relative links
        for href_key in ("href", "source"):
            if href_key in node and isinstance(node[href_key], str):
                href = node[href_key].strip()
                if href.startswith("#"):
                    target_uuid = href[1:].lower()
                    if UUID_RE.match(target_uuid) and target_uuid not in defined_resources:
                        findings.append(
                            Finding(
                                "P0",
                                "P0-5",
                                file_str,
                                f"{jpath}.{href_key}",
                                f"Internal resource reference {href!r} not found in back-matter.resources.",
                            )
                        )
                elif repo_root is not None and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", href) and not href.startswith("#"):
                    # Strip fragment/line suffix if present (e.g. path/to/file.py#L10)
                    rel_part = href.split("#", 1)[0].split("?", 1)[0]
                    if rel_part and not (repo_root / rel_part).exists():
                        findings.append(
                            Finding(
                                "P1",
                                "P1-1",
                                file_str,
                                f"{jpath}.{href_key}",
                                f"Referenced repository path {rel_part!r} does not exist under {repo_root}.",
                            )
                        )

        # Check props for repository path pointers (e.g. name in source-file, evidence-path, code-path)
        if "props" in node and isinstance(node["props"], list):
            for idx, prop in enumerate(node["props"]):
                if not isinstance(prop, dict):
                    continue
                pname = str(prop.get("name", ""))
                pval = str(prop.get("value", ""))
                if repo_root is not None and pname in {"source-file", "file-path", "code-path", "evidence-path", "terraform-module"}:
                    clean_path = pval.split(":", 1)[0].split("#", 1)[0].strip()
                    if clean_path and not (repo_root / clean_path).exists():
                        findings.append(
                            Finding(
                                "P1",
                                "P1-1",
                                file_str,
                                f"{jpath}.props[{idx}]",
                                f"Property {pname!r} points to missing path {clean_path!r} under {repo_root}.",
                            )
                        )

        # Check implemented-requirements quality
        if "implemented-requirements" in node and isinstance(node["implemented-requirements"], list):
            for idx, req in enumerate(node["implemented-requirements"]):
                if not isinstance(req, dict):
                    continue
                rpath = f"{jpath}.implemented-requirements[{idx}]"
                cid = req.get("control-id")
                if not isinstance(cid, str) or not cid.strip():
                    findings.append(Finding("P0", "P0-1", file_str, f"{rpath}.control-id", "Missing or empty control-id."))
                elif not CONTROL_ID_RE.match(cid.strip()):
                    findings.append(
                        Finding(
                            "P1",
                            "P1-6",
                            file_str,
                            f"{rpath}.control-id",
                            f"Non-canonical control-id {cid!r} (OSCAL SP 800-53 uses lowercase e.g. 'ac-3' or 'ia-2.1').",
                        )
                    )
                desc = req.get("description")
                if not isinstance(desc, str) or not desc.strip():
                    # SSP implemented-requirements may place prose in statements[] instead of top-level description
                    if not req.get("statements") and not req.get("by-components"):
                        findings.append(
                            Finding(
                                "P1",
                                "P1-3",
                                file_str,
                                f"{rpath}.description",
                                "Implemented requirement has empty description and no statements/by-components.",
                            )
                        )
                elif PLACEHOLDER_RE.match(desc.strip()):
                    findings.append(
                        Finding(
                            "P1",
                            "P1-3",
                            file_str,
                            f"{rpath}.description",
                            f"Placeholder control description detected: {desc!r}.",
                        )
                    )

        for k, v in node.items():
            walk_refs_and_paths(
                v,
                f"{jpath}.{k}" if jpath else k,
                file_str=file_str,
                findings=findings,
                defined_parties=defined_parties,
                defined_roles=defined_roles,
                defined_components=defined_components,
                defined_resources=defined_resources,
                repo_root=repo_root,
            )
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            walk_refs_and_paths(
                item,
                f"{jpath}[{idx}]",
                file_str=file_str,
                findings=findings,
                defined_parties=defined_parties,
                defined_roles=defined_roles,
                defined_components=defined_components,
                defined_resources=defined_resources,
                repo_root=repo_root,
            )


def lint_file(filepath: Path, repo_root: Path | None) -> tuple[str, str, list[Finding]]:
    """Lint a single OSCAL file and return (model_name, oscal_version, findings)."""
    file_str = str(filepath)
    findings: list[Finding] = []

    data, err = load_oscal_file(filepath)
    if err is not None:
        findings.append(Finding("P0", "P0-1", file_str, "$", err))
        return "unknown", "unknown", findings

    if not isinstance(data, dict) or len(data) != 1:
        findings.append(
            Finding(
                "P0",
                "P0-2",
                file_str,
                "$",
                f"Expected a single top-level OSCAL model wrapper key, found: {list(data.keys()) if isinstance(data, dict) else type(data).__name__}",
            )
        )
        return "unknown", "unknown", findings

    model_name = next(iter(data.keys()))
    if model_name not in OSCAL_ROOT_MODELS:
        findings.append(
            Finding(
                "P0",
                "P0-2",
                file_str,
                model_name,
                f"Unrecognized OSCAL root model {model_name!r}. Expected one of {sorted(OSCAL_ROOT_MODELS)}.",
            )
        )
        return model_name, "unknown", findings

    body = data[model_name]
    if not isinstance(body, dict):
        findings.append(Finding("P0", "P0-2", file_str, model_name, "Root OSCAL model value must be an object."))
        return model_name, "unknown", findings

    # Top-level UUID
    if "uuid" not in body:
        findings.append(Finding("P0", "P0-3", file_str, f"{model_name}.uuid", "Missing required top-level uuid."))

    # Required metadata checks
    oscal_version = "missing"
    meta = body.get("metadata")
    if not isinstance(meta, dict):
        findings.append(Finding("P0", "P0-4", file_str, f"{model_name}.metadata", "Missing required metadata object."))
    else:
        for req_field in ("title", "last-modified", "version", "oscal-version"):
            val = meta.get(req_field)
            if not isinstance(val, str) or not val.strip():
                findings.append(
                    Finding("P0", "P0-4", file_str, f"{model_name}.metadata.{req_field}", f"Missing or empty metadata.{req_field}.")
                )
        lm = meta.get("last-modified")
        if isinstance(lm, str) and lm.strip() and not RFC3339_TZ_RE.match(lm.strip()):
            findings.append(
                Finding(
                    "P0",
                    "P0-4",
                    file_str,
                    f"{model_name}.metadata.last-modified",
                    f"metadata.last-modified ({lm!r}) must be an RFC 3339 date-time with explicit timezone (e.g. Z or -07:00).",
                )
            )
        ov = meta.get("oscal-version")
        if isinstance(ov, str) and ov.strip():
            oscal_version = ov.strip()
            if not OSCAL_VERSION_RE.match(oscal_version):
                findings.append(
                    Finding("P0", "P0-2", file_str, f"{model_name}.metadata.oscal-version", f"Invalid oscal-version format: {oscal_version!r}.")
                )
            elif oscal_version.startswith("1.0."):
                findings.append(
                    Finding(
                        "P2",
                        "P2-5",
                        file_str,
                        f"{model_name}.metadata.oscal-version",
                        f"Document targets older OSCAL {oscal_version}; consider upgrading to 1.1.2+ unless constrained by a downstream tool.",
                    )
                )

    # Collect and deduplicate UUIDs across the whole document
    defined_uuids: dict[str, list[str]] = {}
    collect_uuids(body, model_name, defined_uuids, findings, file_str)
    for uid, locations in defined_uuids.items():
        if len(locations) > 1:
            findings.append(
                Finding(
                    "P0",
                    "P0-3",
                    file_str,
                    locations[1],
                    f"Duplicate UUID {uid} appears at multiple locations: {', '.join(locations)}",
                )
            )

    # Collect defined parties, roles, components, and back-matter resources
    defined_parties: set[str] = set()
    defined_roles: set[str] = set()
    if isinstance(meta, dict):
        for p in meta.get("parties") or []:
            if isinstance(p, dict) and isinstance(p.get("uuid"), str):
                defined_parties.add(p["uuid"].lower())
        for r in meta.get("roles") or []:
            if isinstance(r, dict) and isinstance(r.get("id"), str):
                defined_roles.add(r["id"])

    defined_components: set[str] = set()
    for comp in body.get("components") or []:
        if isinstance(comp, dict) and isinstance(comp.get("uuid"), str):
            defined_components.add(comp["uuid"].lower())
    sys_impl = body.get("system-implementation")
    if isinstance(sys_impl, dict):
        for comp in sys_impl.get("components") or []:
            if isinstance(comp, dict) and isinstance(comp.get("uuid"), str):
                defined_components.add(comp["uuid"].lower())

    defined_resources: set[str] = set()
    back_matter = body.get("back-matter")
    if isinstance(back_matter, dict):
        for res in back_matter.get("resources") or []:
            if isinstance(res, dict) and isinstance(res.get("uuid"), str):
                defined_resources.add(res["uuid"].lower())

    # Component-definition specific checks
    if model_name == "component-definition":
        comps = body.get("components")
        if not comps and not body.get("capabilities"):
            findings.append(
                Finding(
                    "P1",
                    "P1-3",
                    file_str,
                    f"{model_name}.components",
                    "Component definition declares neither components nor capabilities.",
                )
            )
        for idx, comp in enumerate(comps or []):
            if not isinstance(comp, dict):
                continue
            cpath = f"{model_name}.components[{idx}]"
            for req in ("uuid", "type", "title", "description"):
                if not comp.get(req):
                    findings.append(Finding("P0", "P0-1", file_str, f"{cpath}.{req}", f"Component missing required field {req!r}."))
            for ci_idx, ci in enumerate(comp.get("control-implementations") or []):
                if not isinstance(ci, dict):
                    continue
                cipath = f"{cpath}.control-implementations[{ci_idx}]"
                if not ci.get("source"):
                    findings.append(Finding("P1", "P1-5", file_str, f"{cipath}.source", "control-implementation missing source catalog/profile href."))

    walk_refs_and_paths(
        body,
        model_name,
        file_str=file_str,
        findings=findings,
        defined_parties=defined_parties,
        defined_roles=defined_roles,
        defined_components=defined_components,
        defined_resources=defined_resources,
        repo_root=repo_root,
    )

    return model_name, oscal_version, findings


def discover_files(targets: list[str]) -> list[Path]:
    """Expand file and directory targets into candidate OSCAL files."""
    files: list[Path] = []
    for raw in targets:
        p = Path(raw)
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for ext in ("*.json", "*.yaml", "*.yml"):
                files.extend(sorted(p.rglob(ext)))
        else:
            files.append(p)
    return files


def format_markdown(
    file_summaries: list[dict[str, Any]],
    findings: list[Finding],
    tools: dict[str, dict[str, Any]] | None,
) -> str:
    lines: list[str] = ["# OSCAL Pre-Flight Lint Report", ""]
    if tools is not None:
        lines.append("## External OSCAL Tooling Probe")
        lines.append("")
        lines.append("| Tool | Status | Path | Role |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for name, info in tools.items():
            status = "Installed" if info["installed"] else "Not found"
            lines.append(f"| `{name}` | {status} | `{info['path'] or '-'}` | {info['description']} |")
        lines.append("")

    if file_summaries:
        p0 = sum(1 for f in findings if f.severity == "P0")
        p1 = sum(1 for f in findings if f.severity == "P1")
        p2 = sum(1 for f in findings if f.severity == "P2")
        verdict = "FAIL" if p0 > 0 else ("PASS_WITH_WARNINGS" if (p1 > 0 or p2 > 0) else "PASS")
        lines.append(f"**Verdict:** `{verdict}` — **P0:** {p0} | **P1:** {p1} | **P2:** {p2}")
        lines.append("")
        lines.append("## Audited Files")
        lines.append("")
        lines.append("| File | Model | OSCAL Version | Findings |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for s in file_summaries:
            lines.append(f"| `{s['file']}` | `{s['model']}` | `{s['oscal_version']}` | {s['finding_count']} |")
        lines.append("")
        if findings:
            lines.append("## Findings")
            lines.append("")
            lines.append("| Severity | Rule | File | Path | Message |")
            lines.append("| :--- | :--- | :--- | :--- | :--- |")
            for f in findings:
                msg = f.message.replace("|", "\\|")
                lines.append(f"| **{f.severity}** | `{f.rule}` | `{f.file}` | `{f.path}` | {msg} |")
            lines.append("")
        else:
            lines.append("No structural or referential issues detected. Run `oscal-cli`, `trestle`, or `go-oscal` for full Metaschema validation.")
            lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Structural pre-flight linter for NIST OSCAL JSON/YAML files.")
    parser.add_argument("targets", nargs="*", help="OSCAL file(s) or directories to lint.")
    parser.add_argument("--repo-root", type=Path, default=None, help="Repository root for verifying referenced source file paths.")
    parser.add_argument("--check-tools", action="store_true", help="Probe PATH for external OSCAL linters and runtimes.")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format (default: markdown).")
    parser.add_argument("--fail-on", choices=("none", "p0", "p1", "p2"), default="p0", help="Exit non-zero if findings at or above severity exist (default: p0).")
    args = parser.parse_args()

    if not args.targets and not args.check_tools:
        parser.print_help()
        return 2

    tools = check_tools() if args.check_tools else None
    all_findings: list[Finding] = []
    summaries: list[dict[str, Any]] = []

    for fp in discover_files(args.targets):
        if not fp.exists():
            all_findings.append(Finding("P0", "P0-1", str(fp), "$", "Target file does not exist."))
            summaries.append({"file": str(fp), "model": "missing", "oscal_version": "unknown", "finding_count": 1})
            continue
        model, version, file_findings = lint_file(fp, args.repo_root)
        all_findings.extend(file_findings)
        summaries.append(
            {
                "file": str(fp),
                "model": model,
                "oscal_version": version,
                "finding_count": len(file_findings),
            }
        )

    if args.format == "json":
        payload = {
            "tools": tools,
            "files": summaries,
            "findings": [asdict(f) for f in all_findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(format_markdown(summaries, all_findings, tools))

    severities = {f.severity for f in all_findings}
    if args.fail_on == "p0" and "P0" in severities:
        return 1
    if args.fail_on == "p1" and ({"P0", "P1"} & severities):
        return 1
    if args.fail_on == "p2" and severities:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
