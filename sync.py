#!/usr/bin/env python3
"""sync.py — federated 3-tier skills registry sync.

Reads registry.toml (plus optional machine-local ~/.config/skills-sync/local.toml)
and synchronizes three strictly isolated skill tiers without mixing them:
  1. "zeroasterisk" — Public OSS personal & vendored plugins (github.com/zeroasterisk/skills)
  2. "opm"          — Shared team skills (configured in local.toml)
  3. "work"         — Personal work skills (configured in local.toml)

Agent routing (configured in [agents.<name>] or overridden via --agents / --tiers):
  - jetski     : subscribes to all 3 ("zeroasterisk", "opm", "work"). Links plugins
                 into ~/.gemini/config/plugins/, avoids duplicate plugin skill symlinks
                 in ~/.gemini/config/skills/, and skips "work" symlinks once present at
                 native_piper_skills_dir (when auto-mounted natively).
  - cloudcode  : subscribes to 2 ("zeroasterisk", "opm") via cloudcode.json skills.paths.
  - gemini-cli : opt-in symlink dir (~/.gemini/skills), default ("zeroasterisk", "opm").
  - claude     : opt-in symlink dir (~/.claude/skills), default ("zeroasterisk").
  - codex      : opt-in symlink dir (~/.codex/skills), default ("zeroasterisk").

Per-agent exclusions (set in ~/.config/skills-sync/local.toml under [agents.<name>]):
  exclude_skills  = ["name", ...]  skip skills whose SKILL.md `name` or directory name
                                   matches, for that agent only.
  exclude_plugins = ["name", ...]  skip every skill that lives inside plugins/<name>
                                   (a dir with plugin.json), for that agent only.
  Both are honored by every agent kind and by --list-tiers. For jetski, a plugin with
  some (not all) skills excluded is "materialized": a real dir under plugins_dir holding
  per-entry symlinks, minus the excluded skills. A plugin whose skills are ALL excluded
  is skipped entirely (including its agents/ and hooks.json), as if excluded by name.

Observe-only sources & overlap triage (in ~/.config/skills-sync/local.toml):
  [[source]] with `sync = false` classifies externally managed or local skills into a
  tier for --list-tiers and --overlaps without creating/removing symlinks or writing
  catalogs. Under [agents.<name>], optional `disabled_plugins = [...]` reflects plugins
  toggled off in the host UI, and `[agents.<name>.path_prefixes]` maps manifest prefix
  keys (e.g. from plugin skills.json) to local directories for transitive overlap checks.
  `[overlaps.<name>]` records triage decisions (`strategy = "overlay" | "keep-all" |
  "sync"`, optional `winner`, `note`, and `members = [...]` for semantic groups).

Catalog isolation:
  - Repo-tracked ai-catalog.json and ai-catalog.<slug>.json include ONLY "zeroasterisk"
    public sources — zero internal URLs or corp/OPM skills ever enter the git repo.
  - Non-public ("opm", "work") and machine-wide federated ARD catalogs are written to
    ~/.config/skills-sync/.

Usage:
  ./sync.py                                       # sync enabled agents & catalogs
  ./sync.py --list-tiers                          # inspect tiers, counts & agent routing
  ./sync.py --overlaps                            # read-only cross-tier overlap & drift report
  ./sync.py --overlaps --json                     # machine-readable overlap & drift report
  ./sync.py --doctor                              # read-only health, budget, expiry & safety audit
  ./sync.py --doctor --json                       # machine-readable doctor report
  ./sync.py --doctor --probe-mcp [ID ...]         # also probe approved stdio MCP servers (timeout-bounded)
  ./sync.py --dry-run                             # preview all actions without changes
  ./sync.py --agents claude                       # one-shot sync for an opt-in agent
  ./sync.py --agents claude --tiers zeroasterisk,opm

Stdlib only (tomllib, json, os, pathlib). No pyyaml, no jq.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

REGISTRY_DIR = Path(__file__).resolve().parent
REGISTRY_FILE = REGISTRY_DIR / "registry.toml"
PUBLIC_CATALOG_FILE = REGISTRY_DIR / "ai-catalog.json"
PUBLIC_TIER = "zeroasterisk"
KNOWN_TIERS = ("zeroasterisk", "opm", "work")

CLOUDCODE_CANDIDATES = [
    "~/dotfiles/config/cloudcode/cloudcode.json",
    "~/.config/cloudcode/cloudcode.json",
]
DEFAULT_TARGETS = {
    "cloudcode_config": "",
    "gemini_skills_dir": "~/.gemini/config/skills",
    "gemini_plugins_dir": "~/.gemini/config/plugins",
    "local_catalog_dir": "~/.config/skills-sync",
}

ARD_SPEC_VERSION = "1.0"
SKILL_MEDIA_TYPE = "application/ai-skill+md"

DRY_RUN = False
VERBOSE = False
QUIET_LOG = False

MANAGED_WORKSPACE_ROOTS: list[str] = [
    str(REGISTRY_DIR),
    str(Path("~/Workspaces/skills").expanduser()),
]


def register_managed_roots(sources: list[dict], agents_cfg: dict[str, dict]) -> None:
    """Derive managed symlink prefixes dynamically from configured sources and agents."""
    seen = set(MANAGED_WORKSPACE_ROOTS)
    raw_paths: list[str] = []
    for src in sources:
        if not src.get("sync", True):
            continue
        if src.get("path"):
            raw_paths.append(src["path"])
        raw_paths.extend(src.get("fallback_paths", []))
    for cfg in agents_cfg.values():
        if cfg.get("native_piper_skills_dir"):
            raw_paths.append(cfg["native_piper_skills_dir"])

    for raw in raw_paths:
        norm = str(norm_path(raw))
        for candidate in (norm, str(Path(norm).parent) if norm.endswith("/skills") else norm):
            if candidate not in seen:
                seen.add(candidate)
                MANAGED_WORKSPACE_ROOTS.append(candidate)


def log(msg: str) -> None:
    if not QUIET_LOG:
        print(f"[sync] {msg}")


def verbose(msg: str) -> None:
    if VERBOSE:
        print(f"[sync] {msg}")


def dry(msg: str) -> None:
    print(f"[dry-run] {msg}")


def norm_path(raw: str | Path, base: Path = REGISTRY_DIR) -> Path:
    """Normalize path without dereferencing dynamic head/version symlinks."""
    expanded = Path(raw).expanduser()
    if expanded.is_absolute():
        return Path(os.path.abspath(str(expanded)))
    return Path(os.path.abspath(str(base / expanded)))


def find_cloudcode_config(configured: str) -> Path | None:
    if configured:
        return Path(configured).expanduser()
    for candidate in CLOUDCODE_CANDIDATES:
        p = Path(candidate).expanduser()
        if p.is_file():
            return p
    return None


def is_managed_link(link: Path, extra_roots: list[str] | None = None) -> bool:
    """Return True if a symlink points into one of our managed skill/plugin roots."""
    roots = MANAGED_WORKSPACE_ROOTS + (extra_roots or [])
    candidates: list[str] = []
    try:
        raw_target = os.readlink(link)
        if not os.path.isabs(raw_target):
            raw_target = os.path.abspath(str(link.parent / raw_target))
        candidates.append(raw_target)
    except OSError:
        pass
    try:
        candidates.append(str(link.resolve()))
    except OSError:
        pass
    return any(Path(c).is_relative_to(root) for c in candidates for root in roots)


# ---------------------------------------------------------------------------
# SKILL.md frontmatter (handles plain scalars and folded/literal blocks)
# ---------------------------------------------------------------------------

def parse_frontmatter(skill_md: Path) -> dict[str, str]:
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return {}
    if text.startswith("\ufeff"):
        text = text[1:]
    m = re.match(r"\A---\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return {}
    fm: dict[str, str] = {}
    key = None
    folded = False
    buf: list[str] = []

    def flush() -> None:
        nonlocal key, buf
        if key is not None and buf:
            fm[key] = " ".join(s.strip() for s in buf if s.strip())
        key, buf[:] = None, []

    for line in m.group(1).splitlines():
        top = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if top and not line.startswith((" ", "\t")):
            flush()
            key, val = top.group(1), top.group(2).strip()
            folded = val in (">", ">-", "|", "|-")
            if not folded and val:
                fm[key] = val.strip("'\"")
                key = None
        elif key is not None and folded:
            buf.append(line)
    flush()
    return fm


def extract_skill_metadata(skill_md: Path) -> dict[str, object]:
    """Read version, review_after, mtime, size, description length, and disable flag from SKILL.md."""
    fm = parse_frontmatter(skill_md)
    version = fm.get("version", "")
    meta_fields: dict[str, str] = {}
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
        if text.startswith("\ufeff"):
            text = text[1:]
        m = re.match(r"\A---\n(.*?)\n---", text, re.DOTALL)
        if m:
            in_meta = False
            for line in m.group(1).splitlines():
                if not line.startswith((" ", "\t")):
                    if not line.strip():
                        continue
                    in_meta = bool(re.match(r"^metadata:\s*$", line))
                    continue
                if in_meta:
                    kv = re.match(r"^[ \t]+([A-Za-z_][\w-]*):\s*(.*)$", line)
                    if kv:
                        meta_fields[kv.group(1)] = kv.group(2).strip().strip("'\"")
    except OSError:
        pass
    if not version:
        version = meta_fields.get("version", "")
    review_after = meta_fields.get("review_after", "")
    try:
        st = skill_md.stat()
        mtime = datetime.datetime.fromtimestamp(st.st_mtime, datetime.timezone.utc).strftime(
            "%Y-%m-%d"
        )
        size_bytes = st.st_size
    except OSError:
        mtime = ""
        size_bytes = 0
    desc = fm.get("description", "")
    disabled = str(fm.get("disable-model-invocation", "")).lower() == "true"
    return {
        "name": fm.get("name") or skill_md.parent.name,
        "version": version,
        "review_after": review_after,
        "mtime": mtime,
        "size_bytes": size_bytes,
        "desc_chars": len(desc),
        "disabled": disabled,
    }


# ---------------------------------------------------------------------------
# Local overlay merging & Discovery
# ---------------------------------------------------------------------------

def load_registry() -> dict:
    registry = tomllib.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    targets = DEFAULT_TARGETS | registry.get("targets", {})
    local_dir = Path(targets["local_catalog_dir"]).expanduser()
    local_toml = local_dir / "local.toml"
    if not local_toml.is_file():
        return registry

    overlay = tomllib.loads(local_toml.read_text(encoding="utf-8"))
    verbose(f"loaded local overlay: {local_toml}")

    if "targets" in overlay:
        registry["targets"] = registry.get("targets", {}) | overlay["targets"]

    if "agents" in overlay:
        agents = registry.setdefault("agents", {})
        for agent_name, agent_over in overlay["agents"].items():
            merged = agents.get(agent_name, {}) | agent_over
            if isinstance(agents.get(agent_name, {}).get("path_prefixes"), dict) and isinstance(
                agent_over.get("path_prefixes"), dict
            ):
                merged["path_prefixes"] = (
                    agents[agent_name]["path_prefixes"] | agent_over["path_prefixes"]
                )
            agents[agent_name] = merged

    if "source_overrides" in overlay:
        by_name = {s["name"]: s for s in registry.get("source", [])}
        for src_name, src_over in overlay["source_overrides"].items():
            if src_name in by_name:
                by_name[src_name].update(src_over)

    if "source" in overlay:
        registry.setdefault("source", []).extend(overlay["source"])

    if "skill" in overlay:
        skills_over = registry.setdefault("skill", {})
        for sk_name, sk_over in overlay["skill"].items():
            skills_over[sk_name] = skills_over.get(sk_name, {}) | sk_over

    if "overlaps" in overlay:
        overlaps_over = registry.setdefault("overlaps", {})
        for ov_name, ov_cfg in overlay["overlaps"].items():
            overlaps_over[ov_name] = overlaps_over.get(ov_name, {}) | ov_cfg

    if "doctor" in overlay and isinstance(overlay["doctor"], dict):
        doc = registry.setdefault("doctor", {})
        for k, v in overlay["doctor"].items():
            if isinstance(doc.get(k), dict) and isinstance(v, dict):
                merged_sub = dict(doc[k])
                for sk, sv in v.items():
                    if isinstance(merged_sub.get(sk), dict) and isinstance(sv, dict):
                        merged_sub[sk] = merged_sub[sk] | sv
                    else:
                        merged_sub[sk] = sv
                doc[k] = merged_sub
            else:
                doc[k] = v

    return registry


def matches(rel: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat.rstrip("/") + "/*"):
            return True
        if rel == pat.rstrip("/"):
            return True
    return False


def clone_missing(source: dict) -> None:
    clone_to = source.get("clone_to")
    repo = source.get("repo")
    if not clone_to or not repo:
        return
    dest = REGISTRY_DIR / clone_to
    if dest.exists():
        verbose(f"clone: already present: {dest}")
        return
    if DRY_RUN:
        dry(f"would clone {repo} -> {dest}")
        return
    log(f"cloning {repo} -> {dest}")
    subprocess.run(["git", "clone", "--depth", "1", repo, str(dest)], check=True)


def _iter_skill_mds(root: Path) -> list[Path]:
    """Yield SKILL.md paths for a single skill, a plugin dir (even with symlinked skills/), or a tree."""
    direct = root / "SKILL.md"
    if direct.is_file():
        return [direct]
    skills_sub = root / "skills"
    if (root / "plugin.json").is_file() and skills_sub.is_dir():
        return [
            child / "SKILL.md"
            for child in sorted(skills_sub.iterdir())
            if child.is_dir() and (child / "SKILL.md").is_file()
        ]
    found: dict[str, Path] = {}
    for sm in sorted(root.rglob("SKILL.md")):
        found[str(sm)] = sm
    # Also step one level into symlinked child skill dirs when scanning a flat skills directory.
    try:
        for child in sorted(root.iterdir()):
            if child.is_symlink() and child.is_dir():
                sm = child / "SKILL.md"
                if sm.is_file():
                    found[str(sm)] = sm
    except OSError:
        pass
    return [found[k] for k in sorted(found)]


def discover(
    source: dict,
    overrides: dict,
    inactive_out: list[Path] | None = None,
) -> list[dict]:
    tier = source.get("tier", PUBLIC_TIER)
    is_synced = bool(source.get("sync", True))
    candidate_roots = [norm_path(source["path"])]
    for fb in source.get("fallback_paths", []):
        candidate_roots.append(norm_path(fb))

    existing_roots = [r for r in candidate_roots if r.is_dir()]
    if not existing_roots:
        verbose(
            f"skip source (path missing on this machine): {source['name']} @ {candidate_roots[0]}"
        )
        return []

    primary_root = candidate_roots[0]
    include = source.get("include", ["**"])
    exclude = source.get("exclude", [])
    seen_dirs: set[str] = set()
    skills: list[dict] = []

    for root in existing_roots:
        is_fallback = root != primary_root
        for skill_md in _iter_skill_mds(root):
            skill_dir = skill_md.parent
            rel = skill_dir.relative_to(root).as_posix()
            if rel == ".":
                rel = root.name
            if matches(rel, exclude):
                verbose(f"skip (excluded): {source['name']}/{rel}")
                continue
            if include != ["**"] and not matches(rel, include):
                verbose(f"skip (not included): {source['name']}/{rel}")
                continue

            if skill_dir.name in seen_dirs:
                verbose(f"skip (already resolved from primary root): {skill_dir.name}")
                continue

            fm = parse_frontmatter(skill_md)
            name = fm.get("name") or skill_dir.name
            if str(fm.get("disable-model-invocation", "")).lower() == "true":
                verbose(f"note (disable-model-invocation=true): {name}")

            over = overrides.get(name, {}) | overrides.get(skill_dir.name, {})
            if is_synced and over.get("active") is False:
                seen_dirs.add(skill_dir.name)
                if inactive_out is not None:
                    inactive_out.append(skill_md)
                verbose(f"skip (inactive): {name}")
                continue

            seen_dirs.add(skill_dir.name)
            agents_restriction = over.get("agents", source.get("agents"))
            skills.append({
                "name": name,
                "dir_name": skill_dir.name,
                "description": fm.get("description", ""),
                "path": skill_dir,
                "rel": rel,
                "tier": tier,
                "is_fallback": is_fallback,
                "source": source,
                "agents_restriction": agents_restriction,
                "tags": over.get("tags", []),
                "audience": source.get("audience", "personal"),
            })
            origin_note = " (fallback)" if is_fallback else ""
            log(f"resolved [{tier}]: {source['name']}/{rel}{origin_note}")
    return skills


# ---------------------------------------------------------------------------
# Per-Agent Tier Filtering & Sync
# ---------------------------------------------------------------------------

def default_agents_config(targets: dict) -> dict[str, dict]:
    return {
        "jetski": {
            "enabled": True,
            "kind": "jetski",
            "tiers": ["zeroasterisk", "opm", "work"],
            "skills_dir": targets["gemini_skills_dir"],
            "plugins_dir": targets["gemini_plugins_dir"],
            "native_piper_skills_dir": "",
        },
        "cloudcode": {
            "enabled": True,
            "kind": "cloudcode",
            "tiers": ["zeroasterisk", "opm"],
            "config": targets["cloudcode_config"],
        },
    }


def skill_matches_agent_restriction(restriction: list[str] | None, agent_name: str) -> bool:
    if not restriction or "*" in restriction:
        return True
    expanded: set[str] = set(restriction)
    if "gemini" in expanded:
        expanded.update({"jetski", "gemini-cli"})
    return agent_name in expanded


def is_skill_excluded(skill_dir: Path, exclude_skills: set[str], name: str | None = None) -> bool:
    """True if the skill dir name or its SKILL.md frontmatter name is in exclude_skills."""
    if not exclude_skills:
        return False
    if skill_dir.name in exclude_skills:
        return True
    name = name or parse_frontmatter(skill_dir / "SKILL.md").get("name")
    return bool(name) and name in exclude_skills


def plugin_skill_dirs(plugin_dir: Path) -> list[Path]:
    """Skill dirs (containing SKILL.md) directly under plugin_dir/skills."""
    skills_sub = plugin_dir / "skills"
    if not skills_sub.is_dir():
        return []
    return [
        sd for sd in sorted(skills_sub.iterdir()) if sd.is_dir() and (sd / "SKILL.md").is_file()
    ]


def plugin_name_for_skill(s: dict) -> str | None:
    """Name of the nearest enclosing plugin dir (has plugin.json) inside the skill's source root.

    Returns None for skills that do not live in a plugin, so category dirs and skill names
    in plain skill sources never match exclude_plugins.
    """
    depth = len(Path(s["rel"]).parts)
    cur = Path(s["path"])
    for _ in range(depth):
        cur = cur.parent
        if (cur / "plugin.json").is_file():
            return cur.name
    return None


def skill_excluded_for_agent(s: dict, agent_cfg: dict | None) -> bool:
    if not agent_cfg:
        return False
    if is_skill_excluded(Path(s["path"]), set(agent_cfg.get("exclude_skills", [])), s["name"]):
        return True
    ex_plugins = set(agent_cfg.get("exclude_plugins", []))
    return bool(ex_plugins) and plugin_name_for_skill(s) in ex_plugins


def filter_skills_for_agent(
    skills: list[dict],
    agent_name: str,
    allowed_tiers: list[str],
    agent_cfg: dict | None = None,
) -> list[dict]:
    tier_set = set(allowed_tiers)
    return [
        s for s in skills
        if s["tier"] in tier_set
        and skill_matches_agent_restriction(s["agents_restriction"], agent_name)
        and not skill_excluded_for_agent(s, agent_cfg)
    ]


def sync_cloudcode(agent_name: str, agent_cfg: dict, skills: list[dict]) -> None:
    allowed_tiers = agent_cfg.get("tiers", ["zeroasterisk", "opm"])
    matched = filter_skills_for_agent(skills, agent_name, allowed_tiers, agent_cfg)
    paths = [str(s["path"]) for s in matched]
    cfg_path = find_cloudcode_config(agent_cfg.get("config", ""))
    if cfg_path is None or not cfg_path.is_file():
        log(
            f"{agent_name}: no cloudcode.json found "
            f"(looked in {', '.join(CLOUDCODE_CANDIDATES)}), skipping"
        )
        return
    config = json.loads(cfg_path.read_text(encoding="utf-8"))
    config.setdefault("skills", {})["paths"] = paths
    tiers_label = ",".join(allowed_tiers)
    if DRY_RUN:
        dry(f"{agent_name} [{tiers_label}]: would write {cfg_path} skills.paths ({len(paths)} paths)")
        for p in paths:
            dry(f"  {p}")
    else:
        cfg_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        log(f"{agent_name} [{tiers_label}]: updated skills.paths ({len(paths)} skill(s))")


def sync_symlink_dir(
    label: str,
    target_dir: Path,
    wanted: dict[str, Path],
    extra_managed_roots: list[str] | None = None,
) -> None:
    if DRY_RUN:
        dry(f"{label}: would ensure dir: {target_dir}")
    else:
        target_dir.mkdir(parents=True, exist_ok=True)

    if target_dir.is_dir():
        for link in sorted(target_dir.iterdir()):
            if not link.is_symlink():
                continue
            if not is_managed_link(link, extra_managed_roots):
                verbose(f"{label}: skip unmanaged symlink: {link.name}")
                continue
            target_ok = link.exists()
            desired = wanted.get(link.name)
            current_raw = os.readlink(link)
            if desired is None or not target_ok or current_raw != str(desired):
                if DRY_RUN:
                    if desired is None or not target_ok:
                        dry(f"{label}: would remove stale symlink: {link.name}")
                else:
                    link.unlink()
                    if desired is None or not target_ok:
                        log(f"{label}: removed stale symlink: {link.name}")

    for name, path in sorted(wanted.items()):
        link = target_dir / name
        if DRY_RUN:
            dry(f"{label}: would symlink {link} -> {path}")
            continue
        if link.is_symlink():
            if os.readlink(link) == str(path):
                verbose(f"{label}: unchanged {name}")
                continue
            link.unlink()
        elif link.exists():
            verbose(f"{label}: skip existing non-symlink: {link.name}")
            continue
        link.symlink_to(path)
        log(f"{label}: linked {name} -> {path}")


def is_managed_materialized_dir(path: Path, extra_managed_roots: list[str] | None = None) -> bool:
    """Return True if path is a real dir populated solely by managed symlinks (plus optional skills/)."""
    if not path.is_dir() or path.is_symlink():
        return False
    entries = list(path.iterdir())
    if not entries:
        return False
    for child in entries:
        if child.is_symlink():
            if not is_managed_link(child, extra_managed_roots):
                return False
        elif child.is_dir() and child.name == "skills":
            for sub in child.iterdir():
                if not sub.is_symlink() or not is_managed_link(sub, extra_managed_roots):
                    return False
        else:
            return False
    return True


def sync_materialized_plugin(
    label: str,
    target_plugin_dir: Path,
    source_plugin_dir: Path,
    exclude_skills: set[str],
) -> None:
    """Sync a plugin dir via per-entry symlinks, omitting excluded skills locally."""
    wanted_top: dict[str, Path] = {}
    wanted_subskills: dict[str, Path] = {}
    for entry in sorted(source_plugin_dir.iterdir()):
        if entry.name == "skills" and entry.is_dir():
            for sd in plugin_skill_dirs(source_plugin_dir):
                if is_skill_excluded(sd, exclude_skills):
                    verbose(f"{label}: exclude skill {source_plugin_dir.name}/{sd.name}")
                    continue
                wanted_subskills[sd.name] = sd
        else:
            wanted_top[entry.name] = entry

    if target_plugin_dir.is_symlink():
        if not is_managed_link(target_plugin_dir):
            verbose(f"{label}: skip unmanaged symlink plugin {target_plugin_dir.name}")
            return
        if DRY_RUN:
            # Never walk through the symlink: it still points into the source repo.
            dry(f"{label}: would replace symlink {target_plugin_dir} with filtered dir")
            for name, path in sorted(wanted_top.items()):
                dry(f"{label}: would symlink {target_plugin_dir / name} -> {path}")
            for name, path in sorted(wanted_subskills.items()):
                dry(f"{label}: would symlink {target_plugin_dir / 'skills' / name} -> {path}")
            return
        target_plugin_dir.unlink()

    sync_symlink_dir(f"{label} ({source_plugin_dir.name})", target_plugin_dir, wanted_top)
    sync_symlink_dir(
        f"{label} ({source_plugin_dir.name}/skills)",
        target_plugin_dir / "skills",
        wanted_subskills,
    )


def sync_jetski(agent_name: str, agent_cfg: dict, skills: list[dict]) -> None:
    allowed_tiers = agent_cfg.get("tiers", ["zeroasterisk", "opm", "work"])
    skills_dir = Path(agent_cfg.get("skills_dir", "~/.gemini/config/skills")).expanduser()
    plugins_dir = Path(agent_cfg.get("plugins_dir", "~/.gemini/config/plugins")).expanduser()
    native_piper_raw = agent_cfg.get("native_piper_skills_dir", "")
    native_piper_dir = norm_path(native_piper_raw) if native_piper_raw else None
    exclude_plugins = set(agent_cfg.get("exclude_plugins", []))
    exclude_skills = set(agent_cfg.get("exclude_skills", []))

    # 1. Sync zeroasterisk plugins into plugins_dir (if subscribed to zeroasterisk)
    wanted_plugins: dict[str, Path] = {}
    materialized_plugins: dict[str, Path] = {}
    plugin_covered_skill_dirs: set[Path] = set()
    if PUBLIC_TIER in allowed_tiers:
        plugins_root = REGISTRY_DIR / "plugins"
        if plugins_root.is_dir():
            for p in sorted(plugins_root.iterdir()):
                if not (p.is_dir() and (p / "plugin.json").is_file()):
                    continue
                if p.name in exclude_plugins:
                    verbose(f"{agent_name} plugins: skip {p.name} (excluded)")
                    continue
                all_skill_dirs = plugin_skill_dirs(p)
                kept_skill_dirs = [
                    sd for sd in all_skill_dirs if not is_skill_excluded(sd, exclude_skills)
                ]
                if len(kept_skill_dirs) < len(all_skill_dirs):
                    if not kept_skill_dirs:
                        verbose(f"{agent_name} plugins: skip {p.name} (all skills excluded)")
                        continue
                    materialized_plugins[p.name] = p
                    for sd in kept_skill_dirs:
                        plugin_covered_skill_dirs.add(sd.resolve())
                else:
                    wanted_plugins[p.name] = p
                    for sk_md in p.rglob("SKILL.md"):
                        plugin_covered_skill_dirs.add(sk_md.parent.resolve())

    # If a previously materialized plugin dir no longer excludes skills (or plugin is excluded), clean it.
    if plugins_dir.is_dir():
        for entry in sorted(plugins_dir.iterdir()):
            if entry.name not in materialized_plugins and is_managed_materialized_dir(entry):
                if DRY_RUN:
                    dry(f"{agent_name} plugins: would remove materialized dir {entry.name}")
                else:
                    shutil.rmtree(entry)
                    log(f"{agent_name} plugins: removed materialized dir {entry.name}")

    sync_symlink_dir(f"{agent_name} plugins", plugins_dir, wanted_plugins)
    for plug_name, plug_src in sorted(materialized_plugins.items()):
        sync_materialized_plugin(
            f"{agent_name} plugins",
            plugins_dir / plug_name,
            plug_src,
            exclude_skills,
        )

    # 2. Build non-duplicating skills_dir map across subscribed tiers:
    #    - Skip skills already mounted via plugins_dir (zero split-brain duplicates)
    #    - Skip "work" skills already live at native_piper_skills_dir (Jetski auto-mounts Piper HEAD)
    #    - Symlink "opm" skills + pre-submit fallback "work" skills not yet at Piper HEAD
    matched = filter_skills_for_agent(skills, agent_name, allowed_tiers, agent_cfg)
    wanted_skills: dict[str, Path] = {}
    extra_roots = [str(native_piper_dir)] if native_piper_dir else []

    for s in matched:
        s_path: Path = s["path"]
        if not ((s_path / "SKILL.md").is_file() or (s_path / "GEMINI.md").is_file()):
            continue
        try:
            if s_path.resolve() in plugin_covered_skill_dirs:
                verbose(f"{agent_name} skills: skip {s['dir_name']} (mounted via plugin)")
                continue
        except OSError:
            pass

        if (
            s["tier"] == "work"
            and native_piper_dir is not None
            and (native_piper_dir / s["dir_name"] / "SKILL.md").is_file()
        ):
            verbose(
                f"{agent_name} skills: skip {s['dir_name']} "
                f"(natively auto-mounted by Jetski from {native_piper_dir})"
            )
            continue

        wanted_skills[s["dir_name"]] = s_path

    tiers_label = ",".join(allowed_tiers)
    sync_symlink_dir(
        f"{agent_name} skills [{tiers_label}]",
        skills_dir,
        wanted_skills,
        extra_managed_roots=extra_roots,
    )


def sync_generic_agent(agent_name: str, agent_cfg: dict, skills: list[dict]) -> None:
    allowed_tiers = agent_cfg.get("tiers", [PUBLIC_TIER])
    skills_dir = Path(agent_cfg["skills_dir"]).expanduser()
    matched = filter_skills_for_agent(skills, agent_name, allowed_tiers, agent_cfg)
    wanted = {
        s["dir_name"]: s["path"]
        for s in matched
        if (s["path"] / "SKILL.md").is_file()
    }
    tiers_label = ",".join(allowed_tiers)
    sync_symlink_dir(f"{agent_name} [{tiers_label}]", skills_dir, wanted)


# ---------------------------------------------------------------------------
# ARD ai-catalog.json (strict public vs local isolation)
# ---------------------------------------------------------------------------

def safe_urn_part(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "-", text)


def catalog_entry(s: dict) -> dict:
    src = s["source"]
    urn = ":".join([
        "urn",
        "air",
        safe_urn_part(src.get("publisher", "local")),
        safe_urn_part(src.get("namespace", src["name"])),
        safe_urn_part(s["dir_name"]),
    ])
    agents_meta = (
        ",".join(s["agents_restriction"]) if s["agents_restriction"] else f"tier:{s['tier']}"
    )
    entry = {
        "identifier": urn,
        "displayName": s["name"],
        "type": SKILL_MEDIA_TYPE,
        "description": s["description"],
        "tags": s["tags"],
        "metadata": {
            "source": src["name"],
            "tier": s["tier"],
            "audience": s["audience"],
            "agents": agents_meta,
            "relativePath": s["rel"],
        },
    }
    if src.get("url_base"):
        entry["url"] = f"{src['url_base'].rstrip('/')}/{s['rel']}"
    return entry


def make_catalog(host: dict, entries: list[dict]) -> dict:
    return {
        "specVersion": ARD_SPEC_VERSION,
        "host": host,
        "entries": entries,
    }


def write_json_catalog(out: Path, catalog: dict, label: str) -> None:
    count = len(catalog["entries"])
    if DRY_RUN:
        dry(f"would write {label}: {out} ({count} skill(s))")
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
        log(f"catalog: wrote {out} ({count} skill(s))")


def write_catalogs(
    host: dict,
    all_sources: list[dict],
    skills: list[dict],
    local_catalog_dir: Path,
) -> None:
    by_source: dict[str, list[dict]] = {}
    by_tier: dict[str, list[dict]] = {}
    for s in skills:
        by_source.setdefault(s["source"]["name"], []).append(s)
        by_tier.setdefault(s["tier"], []).append(s)

    # 1. Public ("zeroasterisk") catalogs -> REGISTRY_DIR (safe to commit to GitHub)
    public_entries: list[dict] = []
    for src in all_sources:
        tier = src.get("tier", PUBLIC_TIER)
        slug = safe_urn_part(src["name"].replace("/", "-"))
        repo_bundle_file = REGISTRY_DIR / f"ai-catalog.{slug}.json"

        if tier != PUBLIC_TIER:
            # Clean up any historically leaked non-public catalog from REGISTRY_DIR
            if repo_bundle_file.is_file():
                if DRY_RUN:
                    dry(f"would remove leaked non-public catalog from repo: {repo_bundle_file}")
                else:
                    repo_bundle_file.unlink()
                    log(f"catalog: removed non-public catalog from repo: {repo_bundle_file.name}")
            continue

        group = by_source.get(src["name"], [])
        if not group:
            continue
        entries = [catalog_entry(s) for s in group]
        public_entries.extend(entries)
        write_json_catalog(repo_bundle_file, make_catalog(host, entries), f"public bundle ({src['name']})")

    write_json_catalog(PUBLIC_CATALOG_FILE, make_catalog(host, public_entries), "public aggregate")

    # 2. Non-public ("opm", "work") + federated catalogs -> ~/.config/skills-sync/ ONLY
    federated_entries: list[dict] = list(public_entries)
    for tier, group in sorted(by_tier.items()):
        if tier == PUBLIC_TIER:
            continue
        entries = [catalog_entry(s) for s in group]
        federated_entries.extend(entries)
        tier_host = {"displayName": f"{host.get('displayName', 'Skills')} ({tier})", "identifier": f"local/{tier}"}
        write_json_catalog(
            local_catalog_dir / f"ai-catalog.{safe_urn_part(tier)}.json",
            make_catalog(tier_host, entries),
            f"local {tier} catalog",
        )

    fed_host = {"displayName": f"{host.get('displayName', 'Skills')} (Federated)", "identifier": "local/federated"}
    write_json_catalog(
        local_catalog_dir / "ai-catalog.federated.json",
        make_catalog(fed_host, federated_entries),
        "local federated catalog",
    )


def print_tier_report(skills: list[dict], agents_cfg: dict[str, dict]) -> None:
    print("\n=== Skill Tiers Resolved ===")
    all_tiers = list(KNOWN_TIERS) + sorted({s["tier"] for s in skills if s["tier"] not in KNOWN_TIERS})
    for tier in all_tiers:
        tier_skills = [s for s in skills if s["tier"] == tier]
        if not tier_skills and tier not in KNOWN_TIERS:
            continue
        synced = [s for s in tier_skills if s["source"].get("sync", True)]
        observed = [s for s in tier_skills if not s["source"].get("sync", True)]
        sources = sorted({s["source"]["name"] for s in tier_skills})
        detail = f" (synced={len(synced)}, observed={len(observed)})" if observed else ""
        print(f"  - {tier:<14} : {len(tier_skills):>2} skill(s){detail}  sources={sources}")

    synced_skills = [s for s in skills if s["source"].get("sync", True)]
    print("\n=== Agent Tier Subscriptions (synced) ===")
    for agent_name, cfg in agents_cfg.items():
        status = "ENABLED " if cfg.get("enabled", False) else "opt-in  "
        tiers = cfg.get("tiers", [])
        matched = filter_skills_for_agent(synced_skills, agent_name, tiers, cfg)
        print(
            f"  - {agent_name:<12} [{status}] tiers={tiers} -> {len(matched)} skill(s)"
        )
    print()


def _normalize_skill_name(name: str) -> str:
    return re.sub(r"[-_]+", "-", name.strip().lower())


def _version_tuple(ver: str) -> tuple[int, ...]:
    if not ver:
        return ()
    return tuple(int(part) for part in re.findall(r"\d+", ver))


def _is_strictly_newer(candidate: dict, baseline: dict) -> bool:
    vc = _version_tuple(str(candidate.get("version", "")))
    vb = _version_tuple(str(baseline.get("version", "")))
    if vc and vb and vc != vb:
        return vc > vb
    mc = str(candidate.get("mtime", ""))
    mb = str(baseline.get("mtime", ""))
    if mc and mb and mc != mb:
        return mc > mb
    return False


def _real_path_key(path: Path) -> str:
    try:
        real = os.path.realpath(path)
    except OSError:
        real = os.path.abspath(str(path))
    return re.sub(r"/\d+/depot/", "/head/depot/", real)


def _bucket_unmanaged_entry(entry: Path, is_plugin: bool, plugin_name: str | None) -> str:
    if is_plugin and plugin_name:
        return f"plugin:{plugin_name}"
    if entry.is_symlink():
        real = _real_path_key(entry)
        parent_str = str(Path(real).parent)
        m = re.match(r"^.*/(?:head|\d+)/depot/(.+)$", parent_str)
        if m:
            return f"depot:{m.group(1)}"
        home = str(Path.home())
        if parent_str.startswith(home + "/"):
            return "~/" + parent_str[len(home) + 1 :]
        return parent_str
    return "local:standalone"


def _plugin_manifest_disabled(plugin_dir: Path) -> bool:
    pj = plugin_dir / "plugin.json"
    if not pj.is_file():
        return False
    try:
        data = json.loads(pj.read_text(encoding="utf-8"))
        return bool(data.get("disabled", False))
    except (OSError, ValueError):
        return False


def _scan_agent_live_skills(agent_cfg: dict) -> dict[str, dict]:
    """Scan an agent's live skills_dir, plugins_dir, and optional plugin skills.json manifests."""
    live: dict[str, dict] = {}
    skills_dir_raw = agent_cfg.get("skills_dir", "")
    plugins_dir_raw = agent_cfg.get("plugins_dir", "")
    disabled_plugins = set(agent_cfg.get("disabled_plugins", []))
    path_prefixes: dict[str, str] = {
        k.rstrip("/"): str(norm_path(v))
        for k, v in agent_cfg.get("path_prefixes", {}).items()
    }

    if skills_dir_raw:
        sdir = Path(skills_dir_raw).expanduser()
        if sdir.is_dir():
            for child in sorted(sdir.iterdir()):
                sm = child / "SKILL.md"
                if sm.is_file():
                    rk = _real_path_key(sm)
                    live.setdefault(
                        rk,
                        {
                            "entry_dir": child,
                            "skill_md": sm,
                            "is_plugin": False,
                            "plugin_name": None,
                            "plugin_disabled": False,
                            "via": "",
                        },
                    )

    transitive_candidates: list[tuple[Path, str]] = []
    if plugins_dir_raw:
        pdir = Path(plugins_dir_raw).expanduser()
        if pdir.is_dir():
            for plugin in sorted(pdir.iterdir()):
                if not plugin.is_dir():
                    continue
                is_dis = plugin.name in disabled_plugins or _plugin_manifest_disabled(plugin)
                pskills = plugin / "skills"
                if pskills.is_dir():
                    for child in sorted(pskills.iterdir()):
                        sm = child / "SKILL.md"
                        if sm.is_file():
                            rk = _real_path_key(sm)
                            live.setdefault(
                                rk,
                                {
                                    "entry_dir": child,
                                    "skill_md": sm,
                                    "is_plugin": True,
                                    "plugin_name": plugin.name,
                                    "plugin_disabled": is_dis,
                                    "via": "",
                                },
                            )
                sjson = plugin / "skills.json"
                if not is_dis and path_prefixes and sjson.is_file():
                    try:
                        manifest = json.loads(sjson.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        manifest = {}
                    for item in manifest.get("entries", []):
                        raw_rel = item.get("path", "") if isinstance(item, dict) else ""
                        if not raw_rel:
                            continue
                        for pref, root in path_prefixes.items():
                            if raw_rel == pref or raw_rel.startswith(pref + "/"):
                                rest = raw_rel[len(pref) :].lstrip("/")
                                root_abs = Path(os.path.abspath(root))
                                resolved = (
                                    Path(os.path.abspath(str(root_abs / rest))) if rest else root_abs
                                )
                                if resolved.is_relative_to(root_abs) and (resolved / "SKILL.md").is_file():
                                    transitive_candidates.append((resolved, plugin.name))
                                break

    for tdir, plugin_name in transitive_candidates:
        sm = tdir / "SKILL.md"
        rk = _real_path_key(sm)
        live.setdefault(
            rk,
            {
                "entry_dir": tdir,
                "skill_md": sm,
                "is_plugin": False,
                "plugin_name": plugin_name,
                "plugin_disabled": False,
                "via": f"skills.json:{plugin_name}",
            },
        )
    return live


def _evaluate_overlap_triage(
    group_key: str,
    copies: list[dict],
    policy: dict | None,
    primary_agent: str | None,
) -> tuple[str, list[str]]:
    """Compute triage label and warnings for an overlap group."""
    warnings: list[str] = []
    if primary_agent:
        active = [c for c in copies if c["status_by_agent"].get(primary_agent) == "ACTIVE"]
        non_active = [c for c in copies if c["status_by_agent"].get(primary_agent) != "ACTIVE"]
    else:
        active = [c for c in copies if "ACTIVE" in c["status_by_agent"].values()]
        non_active = [c for c in copies if c not in active]

    if not policy:
        label = "UNTRIAGED:MULTIPLE_ACTIVE" if len(active) > 1 else "UNTRIAGED"
        return label, warnings

    strategy = str(policy.get("strategy", "overlay"))
    winner = str(policy.get("winner", "")).strip()

    if strategy == "overlay" and len(active) > 1:
        warnings.append(f"{len(active)} active copies in {primary_agent or 'agent'}")
    if strategy == "overlay" and winner and active:
        if not any(winner in c["source"] or winner == c["tier"] or winner == c["name"] for c in active):
            warnings.append(f"active copy does not match winner '{winner}'")
    if strategy in ("overlay", "sync") and active and non_active:
        check_freshness = policy.get("check_freshness", not bool(policy.get("members")))
        if check_freshness:
            for cand in non_active:
                if cand.get("disabled"):
                    continue
                for act in active:
                    if _is_strictly_newer(cand, act):
                        warnings.append(
                            f"stale winner: {cand['source']}/{cand['name']} "
                            f"({cand['version'] or cand['mtime']}) > active "
                            f"{act['source']}/{act['name']} ({act['version'] or act['mtime']})"
                        )
                        break

    if warnings:
        return f"WARN:{strategy}", warnings
    return f"TRIAGED:{strategy}", warnings


def collect_overlap_report(
    skills: list[dict],
    agents_cfg: dict[str, dict],
    overlaps_cfg: dict[str, dict] | None = None,
    inactive_keys: set[str] | None = None,
) -> dict:
    """Build a read-only cross-tier overlap and unmanaged-drift report."""
    overlaps_cfg = overlaps_cfg or {}
    inactive_keys = inactive_keys or set()
    known_real_keys: set[str] = set()
    entries: list[dict] = []

    live_by_agent: dict[str, dict[str, dict]] = {}
    agent_kept_keys: dict[str, set[str]] = {}
    synced_skills = [s for s in skills if s["source"].get("sync", True)]

    for agent_name, cfg in agents_cfg.items():
        if not cfg.get("enabled", False):
            continue
        tiers = cfg.get("tiers", [])
        kept = filter_skills_for_agent(synced_skills, agent_name, tiers, cfg)
        agent_kept_keys[agent_name] = {_real_path_key(s["path"] / "SKILL.md") for s in kept}
        if cfg.get("skills_dir") or cfg.get("plugins_dir"):
            live_by_agent[agent_name] = _scan_agent_live_skills(cfg)

    primary_agent = "jetski" if "jetski" in live_by_agent else (
        next(iter(live_by_agent)) if live_by_agent else None
    )

    for s in skills:
        skill_md = s["path"] / "SKILL.md"
        real_key = _real_path_key(skill_md)
        known_real_keys.add(real_key)
        meta = extract_skill_metadata(skill_md)
        is_synced = bool(s["source"].get("sync", True))
        status_by_agent: dict[str, str] = {}
        via_str = ""

        if is_synced:
            for agent_name, kept_keys in agent_kept_keys.items():
                if meta["disabled"]:
                    status_by_agent[agent_name] = "DISABLED"
                elif real_key in kept_keys:
                    status_by_agent[agent_name] = "ACTIVE"
                else:
                    status_by_agent[agent_name] = "EXCLUDED"
        else:
            for agent_name, live_map in live_by_agent.items():
                hit = live_map.get(real_key)
                if hit is None:
                    status_by_agent[agent_name] = "ARCHIVED"
                elif hit["plugin_disabled"]:
                    status_by_agent[agent_name] = "DISABLED_PLUGIN"
                elif meta["disabled"]:
                    status_by_agent[agent_name] = "DISABLED"
                else:
                    status_by_agent[agent_name] = "ACTIVE"
                    if hit["via"] and not via_str:
                        via_str = hit["via"]

        entries.append({
            "name": s["name"],
            "norm_name": _normalize_skill_name(s["name"]),
            "dir_name": s["dir_name"],
            "tier": s["tier"],
            "source": s["source"]["name"],
            "synced": is_synced,
            "transitive": bool(via_str),
            "via": via_str,
            "path": str(skill_md),
            "real_key": real_key,
            "version": meta["version"],
            "mtime": meta["mtime"],
            "size_bytes": meta["size_bytes"],
            "desc_chars": meta["desc_chars"],
            "disabled": meta["disabled"],
            "status_by_agent": status_by_agent,
            "bucket": f"{s['tier']}:{s['source']['name']}",
        })

    # Inspect live agent entries not already covered by registry.toml / local.toml sources.
    seen_extra_real: set[str] = set()
    unmanaged_entries: list[dict] = []
    for agent_name, live_map in live_by_agent.items():
        for real_key, hit in sorted(live_map.items()):
            if real_key in known_real_keys or real_key in inactive_keys or real_key in seen_extra_real:
                continue
            seen_extra_real.add(real_key)
            skill_md = hit["skill_md"]
            entry_dir = hit["entry_dir"]
            meta = extract_skill_metadata(skill_md)
            is_trans = bool(hit["via"])
            if hit["plugin_disabled"]:
                st = "DISABLED_PLUGIN"
            elif meta["disabled"]:
                st = "DISABLED"
            else:
                st = "ACTIVE"
            if is_trans:
                tier = "shared"
                source = hit["via"]
                bucket = hit["via"]
            else:
                tier = "unmanaged"
                bucket = _bucket_unmanaged_entry(entry_dir, hit["is_plugin"], hit["plugin_name"])
                source = bucket
            rec = {
                "name": meta["name"],
                "norm_name": _normalize_skill_name(str(meta["name"])),
                "dir_name": entry_dir.name,
                "tier": tier,
                "source": source,
                "synced": False,
                "transitive": is_trans,
                "via": hit["via"],
                "path": str(skill_md),
                "real_key": real_key,
                "version": meta["version"],
                "mtime": meta["mtime"],
                "size_bytes": meta["size_bytes"],
                "desc_chars": meta["desc_chars"],
                "disabled": meta["disabled"] or hit["plugin_disabled"],
                "status_by_agent": {agent_name: st},
                "bucket": bucket,
            }
            entries.append(rec)
            if tier == "unmanaged":
                unmanaged_entries.append(rec)

    # Deduplicate entries by real_key when multiple entries point to the same file.
    deduped_entries: list[dict] = []
    seen_entry_keys: set[str] = set()
    for e in entries:
        if e["real_key"] in seen_entry_keys:
            continue
        seen_entry_keys.add(e["real_key"])
        deduped_entries.append(e)
    entries = deduped_entries

    # Group duplicates by normalized name (- / _ folded, case-insensitive).
    by_norm: dict[str, list[dict]] = {}
    for e in entries:
        by_norm.setdefault(e["norm_name"], []).append(e)

    overlaps: list[dict] = []
    emitted_keys: set[str] = set()
    for norm_name, group in sorted(by_norm.items()):
        if len(group) < 2:
            continue
        exact_names = {g["name"] for g in group}
        kind = "exact" if len(exact_names) == 1 else "normalized"
        sorted_group = sorted(
            group,
            key=lambda g: (_version_tuple(str(g["version"])), g["mtime"], g["size_bytes"]),
            reverse=True,
        )
        policy = overlaps_cfg.get(norm_name)
        triage, warnings = _evaluate_overlap_triage(norm_name, sorted_group, policy, primary_agent)
        overlaps.append({
            "norm_name": norm_name,
            "kind": kind,
            "tiers": sorted({g["tier"] for g in sorted_group}),
            "triage": triage,
            "warnings": warnings,
            "note": str(policy.get("note", "")) if policy else "",
            "copies": sorted_group,
        })
        emitted_keys.add(norm_name)

    # Explicit semantic overlap groups configured via [overlaps.<name>].members.
    for group_name, policy in sorted(overlaps_cfg.items()):
        members = policy.get("members") if isinstance(policy, dict) else None
        if not members or group_name in emitted_keys:
            continue
        wanted_norms = {_normalize_skill_name(str(m)) for m in members}
        group = [
            e for e in entries
            if e["norm_name"] in wanted_norms or _normalize_skill_name(e["dir_name"]) in wanted_norms
        ]
        if len(group) < 2:
            continue
        sorted_group = sorted(
            group,
            key=lambda g: (_version_tuple(str(g["version"])), g["mtime"], g["size_bytes"]),
            reverse=True,
        )
        triage, warnings = _evaluate_overlap_triage(group_name, sorted_group, policy, primary_agent)
        overlaps.append({
            "norm_name": group_name,
            "kind": "semantic",
            "tiers": sorted({g["tier"] for g in sorted_group}),
            "triage": triage,
            "warnings": warnings,
            "note": str(policy.get("note", "")),
            "copies": sorted_group,
        })

    # Group unmanaged drift by bucket.
    drift_by_bucket: dict[str, list[dict]] = {}
    for u in unmanaged_entries:
        drift_by_bucket.setdefault(u["bucket"], []).append(u)

    drift_buckets = [
        {
            "bucket": bucket,
            "count": len(items),
            "desc_chars": sum(i["desc_chars"] for i in items),
            "approx_tokens": round(sum(i["desc_chars"] for i in items) / 4),
            "disabled_count": sum(1 for i in items if i["disabled"]),
            "skills": sorted(i["name"] for i in items),
        }
        for bucket, items in sorted(
            drift_by_bucket.items(),
            key=lambda kv: (-len(kv[1]), -sum(i["desc_chars"] for i in kv[1]), kv[0]),
        )
    ]

    # Per-agent live summary and per-tier summary.
    agent_summaries: dict[str, dict] = {}
    for agent_name in sorted(agent_kept_keys):
        act_cfg = [
            e for e in entries
            if e["status_by_agent"].get(agent_name) == "ACTIVE" and not e["transitive"]
        ]
        act_tr = [
            e for e in entries
            if e["status_by_agent"].get(agent_name) == "ACTIVE" and e["transitive"]
        ]
        excl = [e for e in entries if e["status_by_agent"].get(agent_name) == "EXCLUDED"]
        dis = [
            e for e in entries
            if e["status_by_agent"].get(agent_name) in ("DISABLED", "DISABLED_PLUGIN")
        ]
        arch = [e for e in entries if e["status_by_agent"].get(agent_name) == "ARCHIVED"]
        agent_summaries[agent_name] = {
            "active_config_skills": len(act_cfg),
            "active_config_approx_tokens": round(sum(e["desc_chars"] for e in act_cfg) / 4),
            "active_transitive_skills": len(act_tr),
            "active_transitive_approx_tokens": round(sum(e["desc_chars"] for e in act_tr) / 4),
            "excluded_skills": len(excl),
            "disabled_skills": len(dis),
            "archived_skills": len(arch),
        }

    tier_counts: dict[str, int] = {}
    for e in entries:
        tier_counts[e["tier"]] = tier_counts.get(e["tier"], 0) + 1

    managed_entries = [e for e in entries if e["tier"] != "unmanaged"]
    unmanaged_desc_chars = sum(u["desc_chars"] for u in unmanaged_entries)
    warn_count = sum(1 for ov in overlaps if ov["triage"].startswith(("WARN:", "UNTRIAGED")))
    return {
        "summary": {
            "managed_skills": len(synced_skills),
            "observed_skills": len(skills) - len(synced_skills),
            "transitive_skills": sum(1 for e in entries if e["transitive"]),
            "unmanaged_skills": len(unmanaged_entries),
            "overlap_groups": len(overlaps),
            "attention_overlaps": warn_count,
            "managed_approx_tokens": round(sum(e["desc_chars"] for e in managed_entries if not e["transitive"]) / 4),
            "unmanaged_approx_tokens": round(unmanaged_desc_chars / 4),
            "tiers": dict(sorted(tier_counts.items())),
            "agents": agent_summaries,
        },
        "overlaps": overlaps,
        "unmanaged_buckets": drift_buckets,
    }


def print_overlap_report(report: dict, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(report, indent=2))
        return

    s = report["summary"]
    print("\n=== Cross-Tier Overlap & Drift Summary ===")
    print(
        f"  synced={s['managed_skills']}  observed={s['observed_skills']}  "
        f"transitive={s['transitive_skills']}  unmanaged={s['unmanaged_skills']} "
        f"(~{s['unmanaged_approx_tokens']} tok)  "
        f"overlaps={s['overlap_groups']} ({s['attention_overlaps']} need attention)"
    )
    if s.get("tiers"):
        tiers_line = "  ".join(f"{k}={v}" for k, v in s["tiers"].items())
        print(f"  tiers: {tiers_line}")
    for agent_name, a in s.get("agents", {}).items():
        tr = f" +{a['active_transitive_skills']} transitive" if a["active_transitive_skills"] else ""
        print(
            f"  agent[{agent_name}]: active={a['active_config_skills']} "
            f"(~{a['active_config_approx_tokens']} tok){tr}  "
            f"excluded={a['excluded_skills']}  disabled={a['disabled_skills']}  "
            f"archived={a['archived_skills']}"
        )

    print("\n=== Overlaps (newest first) ===")
    if not report["overlaps"]:
        print("  (none)")
    for ov in report["overlaps"]:
        tiers_str = ", ".join(ov["tiers"])
        print(f"  * {ov['norm_name']} [{ov['kind']}] [{ov['triage']}] tiers=[{tiers_str}]")
        if ov.get("note"):
            print(f"      note: {ov['note']}")
        for w in ov.get("warnings", []):
            print(f"      WARN: {w}")
        for c in ov["copies"]:
            ver = f"v{c['version']}" if c["version"] else "v?"
            st = ",".join(f"{a}:{v}" for a, v in sorted(c["status_by_agent"].items())) or "-"
            kb = c["size_bytes"] / 1024
            print(
                f"      - {c['tier']:<12} {c['source']:<32} "
                f"{c['name']:<32} {ver:<8} {c['mtime']}  {kb:>5.1f}KB  {c['desc_chars']:>4}c  [{st}]"
            )

    print("\n=== Unmanaged Drift (outside registry.toml + local.toml) ===")
    if not report["unmanaged_buckets"]:
        print("  (none)")
    for b in report["unmanaged_buckets"]:
        dis = f" ({b['disabled_count']} off)" if b["disabled_count"] else ""
        preview = ", ".join(b["skills"][:6])
        if len(b["skills"]) > 6:
            preview += f", +{len(b['skills']) - 6} more"
        print(
            f"  - {b['bucket']:<38} {b['count']:>2} skill(s){dis:<9} "
            f"~{b['approx_tokens']:>4} tok | {preview}"
        )
    print()


# ---------------------------------------------------------------------------
# Read-only --doctor health, budget, expiry & safety checks
# ---------------------------------------------------------------------------

_IDENT_SEG_RE = re.compile(r"^[A-Za-z0-9._:+@-]+$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_GLOB_BAD_RE = re.compile(r"[\x00-\x1f\x7f'\"`$;|&<>()\\\s]")
_MCP_MANIFEST_CANDIDATES = ("mcp_config.json", "mcp.json", ".mcp.json")


def validate_identifier(
    value: object,
    *,
    allow_slash: bool = False,
    allow_glob: bool = False,
) -> str | None:
    """Return an error reason if value contains traversal, separators, or shell metacharacters."""
    if not isinstance(value, str) or not value:
        return "must be a non-empty string"
    if "\\" in value:
        return "contains backslash"
    if value.startswith("/"):
        return "must not start with '/'"
    if allow_glob:
        if _GLOB_BAD_RE.search(value):
            return "contains whitespace or disallowed shell characters"
        if any(s in (".", "..") for s in value.split("/")):
            return "contains '.' or '..' path segment"
        return None
    if allow_slash:
        segs = value.split("/")
        if any(s == "" for s in segs):
            return "contains empty path segment"
        for seg in segs:
            if seg in (".", ".."):
                return "contains '.' or '..' path segment"
            if not _IDENT_SEG_RE.match(seg):
                return f"segment {seg!r} contains disallowed characters"
        return None
    if value in (".", ".."):
        return "must not be '.' or '..'"
    if "/" in value:
        return "must not contain '/'"
    if not _IDENT_SEG_RE.match(value):
        return "contains disallowed characters"
    return None


def _parse_iso_date(raw: object) -> datetime.date | None:
    if isinstance(raw, datetime.date) and not isinstance(raw, datetime.datetime):
        return raw
    if isinstance(raw, str) and _ISO_DATE_RE.match(raw.strip()):
        try:
            return datetime.date.fromisoformat(raw.strip())
        except ValueError:
            return None
    return None


def _expand_plugin_vars(text: str, plugin_dir: Path | None) -> str:
    if plugin_dir is None:
        return text
    root = str(plugin_dir)
    return text.replace("${PLUGIN_ROOT}", root).replace("${CLAUDE_PLUGIN_ROOT}", root)


def _resolve_stdio_command(command: str, plugin_dir: Path | None) -> tuple[str | None, str]:
    """Expand plugin vars and locate an executable command without invoking a shell."""
    expanded = os.path.expanduser(_expand_plugin_vars(command, plugin_dir))
    if not expanded or "\x00" in expanded:
        return None, expanded
    if "/" in expanded:
        base = plugin_dir if plugin_dir is not None else Path.cwd()
        candidate = (
            Path(expanded)
            if Path(expanded).is_absolute()
            else Path(os.path.abspath(str(base / expanded)))
        )
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate), expanded
        return None, str(candidate)
    return shutil.which(expanded), expanded


def _read_line_until(fd: int, buf: bytearray, deadline: float) -> bytes | None:
    """Read one newline-terminated chunk from fd before deadline; None on timeout, b'' on EOF."""
    while True:
        nl = buf.find(b"\n")
        if nl != -1:
            line = bytes(buf[: nl + 1])
            del buf[: nl + 1]
            return line
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            return None
        chunk = os.read(fd, 4096)
        if not chunk:
            if buf:
                line = bytes(buf)
                buf.clear()
                return line
            return b""
        buf.extend(chunk)


def _drain_nonblocking(fd: int, limit: int = 512) -> str:
    chunks: list[bytes] = []
    total = 0
    try:
        while total < limit:
            ready, _, _ = select.select([fd], [], [], 0.0)
            if not ready:
                break
            chunk = os.read(fd, limit - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError:
        pass
    return b"".join(chunks).decode("utf-8", errors="replace").strip()


def _sanitize_preview(text: str, limit: int = 120) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."


def _terminate_proc_group(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    use_pg = hasattr(os, "killpg")
    for sig, wait_s in ((signal.SIGTERM, 0.2), (signal.SIGKILL, 1.0)):
        if proc.poll() is not None:
            break
        try:
            if use_pg:
                os.killpg(proc.pid, sig)
            elif sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=wait_s)
        except subprocess.TimeoutExpired:
            pass


def _probe_mcp_stdio(
    resolved_cmd: str,
    args: list[str],
    extra_env: dict[str, object],
    plugin_dir: Path | None,
    timeout: float,
) -> dict[str, object]:
    """Spawn an approved stdio MCP server and verify NDJSON JSON-RPC initialize framing."""
    env = dict(os.environ)
    for k, v in extra_env.items():
        if isinstance(k, str) and isinstance(v, str):
            env[k] = _expand_plugin_vars(v, plugin_dir)
    argv = [resolved_cmd, *[_expand_plugin_vars(str(a), plugin_dir) for a in args]]
    cwd = str(plugin_dir) if plugin_dir is not None else None

    t0 = time.monotonic()
    deadline = t0 + max(0.05, timeout)
    try:
        if hasattr(os, "killpg"):
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=env,
                start_new_session=True,
            )
        else:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
    except OSError as exc:
        return {"probe": "fail_exit", "error": f"failed to spawn: {exc}"}

    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    out_fd = proc.stdout.fileno()
    err_fd = proc.stderr.fileno()
    buf = bytearray()
    result: dict[str, object] = {"probe": "fail_timeout", "error": f"timed out after {timeout:.1f}s"}
    try:
        init_req = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "skills-sync-doctor", "version": "1.0"},
            },
        }, separators=(",", ":")) + "\n"
        try:
            proc.stdin.write(init_req.encode("utf-8"))
            proc.stdin.flush()
        except OSError:
            pass

        init_ok = False
        for _ in range(25):
            raw = _read_line_until(out_fd, buf, deadline)
            if raw is None:
                result = {
                    "probe": "fail_timeout",
                    "error": f"timed out after {timeout:.1f}s waiting for initialize",
                }
                break
            if raw == b"":
                rc = proc.poll()
                err_tail = _sanitize_preview(_drain_nonblocking(err_fd), 160)
                detail = f" (stderr: {err_tail})" if err_tail else ""
                result = {
                    "probe": "fail_exit",
                    "error": f"exited before initialize response (rc={rc}){detail}",
                }
                break
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except ValueError:
                result = {
                    "probe": "fail_framing",
                    "error": f"non-JSON stdout before JSON-RPC response: {_sanitize_preview(text)!r}",
                }
                break
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                result = {
                    "probe": "fail_framing",
                    "error": f"non-JSON-RPC stdout object: {_sanitize_preview(text)!r}",
                }
                break
            if msg.get("id") != 1:
                continue
            if "error" in msg:
                err_obj = msg["error"]
                err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
                result = {"probe": "fail_rpc", "error": f"initialize error: {_sanitize_preview(str(err_msg))}"}
                break
            init_ok = True
            result = {"probe": "ok", "elapsed_ms": round((time.monotonic() - t0) * 1000)}
            break

        if init_ok and (deadline - time.monotonic()) > 0.1:
            payload = (
                '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
                '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n'
            )
            try:
                proc.stdin.write(payload.encode("utf-8"))
                proc.stdin.flush()
                for _ in range(25):
                    raw = _read_line_until(out_fd, buf, deadline)
                    if not raw:
                        break
                    text = raw.decode("utf-8", errors="replace").strip()
                    if not text:
                        continue
                    try:
                        msg = json.loads(text)
                    except ValueError:
                        break
                    if isinstance(msg, dict) and msg.get("id") == 2:
                        res_obj = msg.get("result")
                        tools = res_obj.get("tools") if isinstance(res_obj, dict) else None
                        if isinstance(tools, list):
                            result["live_tool_count"] = len(tools)
                            result["live_schema_bytes"] = len(json.dumps(tools, separators=(",", ":")))
                        break
            except OSError:
                pass
    finally:
        _terminate_proc_group(proc)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except OSError:
                pass
    return result


def _read_char_len(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return 0


def _read_json_file(path: Path) -> tuple[object | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def _display_path(path: Path) -> str:
    s = str(path)
    home = str(Path.home())
    return "~/" + s[len(home) + 1 :] if s.startswith(home + "/") else s


def _collect_agent_rules(
    agent_cfg: dict,
    plugins_dir: Path | None,
    disabled_plugins: set[str],
    path_prefixes: dict[str, str],
    active_skill_dirs: list[Path],
) -> tuple[list[dict], list[dict]]:
    """Collect always-on rule files and scoped GEMINI.md files with character counts."""
    rules: list[dict] = []
    scoped: list[dict] = []
    seen_rules: set[str] = set()
    seen_scoped: set[str] = set()

    def add_rule(path: Path, source: str, bucket: list[dict], seen: set[str]) -> None:
        if not path.is_file():
            return
        rk = _real_path_key(path)
        if rk in seen:
            return
        seen.add(rk)
        chars = _read_char_len(path)
        if chars == 0:
            return
        bucket.append({
            "source": source,
            "path": _display_path(path),
            "chars": chars,
            "approx_tokens": round(chars / 4),
        })

    candidate_paths: list[tuple[Path, str]] = []
    if plugins_dir is not None:
        parent = plugins_dir.parent
        candidate_paths.append((parent / "rules", "agent:rules"))
        candidate_paths.append((parent / "GEMINI.md", "agent:GEMINI.md"))
    for raw in agent_cfg.get("rules_paths", []) or []:
        if isinstance(raw, str) and raw:
            p = Path(raw).expanduser()
            candidate_paths.append((p, f"config:{p.name}"))

    for p, label in candidate_paths:
        if p.is_file():
            add_rule(p, label, rules, seen_rules)
        elif p.is_dir():
            for md in sorted(p.glob("*.md")):
                add_rule(md, f"{label}/{md.name}", rules, seen_rules)

    if plugins_dir is not None and plugins_dir.is_dir():
        for plugin in sorted(plugins_dir.iterdir()):
            if not plugin.is_dir():
                continue
            if plugin.name in disabled_plugins or _plugin_manifest_disabled(plugin):
                continue
            prules = plugin / "rules"
            if prules.is_dir():
                for md in sorted(prules.glob("*.md")):
                    add_rule(md, f"plugin:{plugin.name}/rules/{md.name}", rules, seen_rules)
            rjson = plugin / "rules.json"
            if path_prefixes and rjson.is_file():
                data, err = _read_json_file(rjson)
                if not err and isinstance(data, dict):
                    for item in data.get("entries", []) or []:
                        raw_rel = item.get("path", "") if isinstance(item, dict) else ""
                        if not raw_rel:
                            continue
                        for pref, root in path_prefixes.items():
                            if raw_rel == pref or raw_rel.startswith(pref + "/"):
                                rest = raw_rel[len(pref) :].lstrip("/")
                                root_abs = Path(os.path.abspath(root))
                                resolved = (
                                    Path(os.path.abspath(str(root_abs / rest))) if rest else root_abs
                                )
                                if resolved.is_relative_to(root_abs):
                                    if resolved.is_file():
                                        add_rule(resolved, f"rules.json:{plugin.name}/{resolved.name}", rules, seen_rules)
                                    elif resolved.is_dir():
                                        for md in sorted(resolved.glob("*.md")):
                                            add_rule(md, f"rules.json:{plugin.name}/{md.name}", rules, seen_rules)
                                break
            add_rule(plugin / "GEMINI.md", f"plugin:{plugin.name}/GEMINI.md", scoped, seen_scoped)

    for sdir in active_skill_dirs:
        add_rule(sdir / "GEMINI.md", f"skill:{sdir.name}/GEMINI.md", scoped, seen_scoped)

    rules.sort(key=lambda r: (-r["chars"], r["source"]))
    scoped.sort(key=lambda r: (-r["chars"], r["source"]))
    return rules, scoped


def collect_doctor_report(
    registry: dict,
    skills: list[dict],
    agents_cfg: dict[str, dict],
    *,
    selected_agents: list[str] | None = None,
    inactive_keys: set[str] | None = None,
    probe_mcp: list[str] | None = None,
    mcp_timeout: float = 5.0,
    today: datetime.date | None = None,
) -> dict:
    """Build a read-only doctor report covering safety, expiry, MCP manifests/probes, and tokens."""
    today_date = today or datetime.date.today()
    doctor_cfg = registry.get("doctor") if isinstance(registry.get("doctor"), dict) else {}
    overrides = registry.get("skill") if isinstance(registry.get("skill"), dict) else {}
    overlaps_cfg = registry.get("overlaps") if isinstance(registry.get("overlaps"), dict) else {}
    sources = registry.get("source") if isinstance(registry.get("source"), list) else []
    approved_mcp = {
        str(x) for x in doctor_cfg.get("approved_mcp_servers", []) if isinstance(x, str)
    }
    requested_mcp = set(probe_mcp) if probe_mcp else set()
    matched_requested_mcp: set[str] = set()

    findings: list[dict[str, str]] = []

    def add_finding(severity: str, check: str, target: str, message: str) -> None:
        findings.append({
            "severity": severity,
            "check": check,
            "target": target,
            "message": message,
        })

    def check_id(val: object, target: str, *, allow_slash: bool = False, allow_glob: bool = False) -> None:
        reason = validate_identifier(val, allow_slash=allow_slash, allow_glob=allow_glob)
        if reason:
            add_finding("error", "path_safety", target, f"unsafe identifier {val!r}: {reason}")

    # 1. Identifier & path-safety checks across config, sources, skills, and manifests.
    for src in sources:
        if not isinstance(src, dict):
            continue
        sname = src.get("name", "")
        check_id(sname, f"source:{sname}", allow_slash=True)
        for field in ("include", "exclude"):
            for pat in src.get(field, []) or []:
                check_id(pat, f"source:{sname}.{field}", allow_glob=True)

    for key in overrides:
        check_id(key, f"skill:{key}")
    for key, pol in overlaps_cfg.items():
        check_id(key, f"overlaps:{key}")
        if isinstance(pol, dict):
            for mem in pol.get("members", []) or []:
                check_id(mem, f"overlaps:{key}.members")

    plugins_repo_root = REGISTRY_DIR / "plugins"
    if plugins_repo_root.is_dir():
        for entry in sorted(plugins_repo_root.iterdir()):
            if entry.is_dir() or entry.is_symlink():
                check_id(entry.name, f"repo:plugins/{entry.name}")

    for s in skills:
        check_id(s["dir_name"], f"skill_dir:{s['source']['name']}/{s['rel']}")
        check_id(s["name"], f"skill_name:{s['source']['name']}/{s['rel']}")

    # 2. review_after expiry checks (from [skill.<name>], [[source]], and SKILL.md metadata).
    review_rows: list[dict[str, object]] = []
    seen_reviews: set[tuple[str, str]] = set()

    def record_review(kind: str, name: str, source_label: str, raw_date: object, note: str = "") -> None:
        rk = (kind, _normalize_skill_name(name))
        if rk in seen_reviews:
            return
        seen_reviews.add(rk)
        parsed = _parse_iso_date(raw_date)
        if parsed is None:
            review_rows.append({
                "kind": kind,
                "name": name,
                "source": source_label,
                "review_after": str(raw_date),
                "days_remaining": None,
                "status": "invalid",
                "note": note,
            })
            add_finding(
                "error",
                "review_after",
                f"{kind}:{name}",
                f"invalid review_after date {raw_date!r} (expected YYYY-MM-DD)",
            )
            return
        delta = (parsed - today_date).days
        suffix = f" ({note})" if note else ""
        if delta < 0:
            status = "expired"
            add_finding(
                "warn",
                "review_after",
                f"{kind}:{name}",
                f"review_after {parsed.isoformat()} expired {-delta} day(s) ago{suffix}",
            )
        elif delta == 0:
            status = "due_today"
            add_finding(
                "warn",
                "review_after",
                f"{kind}:{name}",
                f"review_after {parsed.isoformat()} is due today{suffix}",
            )
        else:
            status = "ok"
        review_rows.append({
            "kind": kind,
            "name": name,
            "source": source_label,
            "review_after": parsed.isoformat(),
            "days_remaining": delta,
            "status": status,
            "note": note,
        })

    for sk_name, sk_cfg in sorted(overrides.items()):
        if isinstance(sk_cfg, dict) and "review_after" in sk_cfg:
            record_review(
                "skill",
                sk_name,
                f"config:[skill.{sk_name}]",
                sk_cfg["review_after"],
                str(sk_cfg.get("note", "")),
            )

    for src in sources:
        if isinstance(src, dict) and "review_after" in src:
            sname = str(src.get("name", ""))
            record_review("source", sname, f"source:{sname}", src["review_after"], str(src.get("note", "")))

    for s in skills:
        meta = extract_skill_metadata(s["path"] / "SKILL.md")
        raw_ra = meta.get("review_after", "")
        if raw_ra:
            record_review("skill", str(s["name"]), f"SKILL.md:{s['source']['name']}/{s['rel']}", raw_ra)

    review_rows.sort(key=lambda r: (str(r["review_after"]), str(r["name"])))

    # 3. Per-agent overlap reuse, MCP manifests/probes, rules, and token budgets.
    agent_names = (
        list(selected_agents)
        if selected_agents
        else [name for name, cfg in agents_cfg.items() if cfg.get("enabled", False)]
    )
    eval_agents = {
        k: (dict(v, enabled=True) if k in agent_names else v)
        for k, v in agents_cfg.items()
    }
    overlap_report = collect_overlap_report(
        skills,
        eval_agents,
        overlaps_cfg=overlaps_cfg,
        inactive_keys=inactive_keys,
    )
    overlap_agents = overlap_report["summary"]["agents"]

    agents_out: dict[str, dict] = {}
    total_probed = 0
    total_refused = 0

    for agent_name in agent_names:
        cfg = agents_cfg[agent_name]
        for field in ("exclude_skills", "exclude_plugins", "disabled_plugins"):
            for item in cfg.get(field, []) or []:
                check_id(item, f"agents.{agent_name}.{field}")

        kind = str(cfg.get("kind", "symlink-dir"))
        skills_dir_raw = str(cfg.get("skills_dir", ""))
        plugins_dir_raw = str(cfg.get("plugins_dir", ""))
        skills_dir = Path(skills_dir_raw).expanduser() if skills_dir_raw else None
        plugins_dir = Path(plugins_dir_raw).expanduser() if plugins_dir_raw else None
        disabled_plugins = {str(x) for x in cfg.get("disabled_plugins", []) or []}
        path_prefixes = {
            str(k).rstrip("/"): str(norm_path(v))
            for k, v in (cfg.get("path_prefixes") or {}).items()
        }

        if skills_dir is not None and skills_dir.is_dir():
            for child in sorted(skills_dir.iterdir()):
                if child.is_dir() or child.is_symlink():
                    check_id(child.name, f"{agent_name}:skills/{child.name}")
                    sm = child / "SKILL.md"
                    if sm.is_file():
                        fm_name = parse_frontmatter(sm).get("name")
                        if fm_name:
                            check_id(fm_name, f"{agent_name}:skills/{child.name}:name")

        expected_mcp = str(cfg.get("mcp_expected_file") or ("mcp_config.json" if kind == "jetski" else "mcp.json"))
        alt_mcp_files = [f for f in _MCP_MANIFEST_CANDIDATES if f != expected_mcp]

        mcp_manifests: list[dict[str, object]] = []
        raw_server_specs: list[tuple[str, Path | None, str, dict, str]] = []
        seen_server_keys: set[tuple[str, str]] = set()

        def ingest_mcp_data(scope: str, plugin_dir: Path | None, data: object, manifest_path: Path) -> None:
            if not isinstance(data, dict):
                add_finding("error", "mcp_manifest", f"{agent_name}:{scope}", f"{manifest_path.name} root must be a JSON object")
                return
            servers = data.get("mcpServers")
            if servers is None:
                return
            if not isinstance(servers, dict):
                add_finding("error", "mcp_manifest", f"{agent_name}:{scope}", f"{manifest_path.name} mcpServers must be an object")
                return
            for srv_name, srv_cfg in sorted(servers.items()):
                check_id(srv_name, f"{agent_name}:mcp:{scope}:{srv_name}")
                if not isinstance(srv_cfg, dict):
                    add_finding("error", "mcp_manifest", f"{agent_name}:{scope}:{srv_name}", "server entry must be an object")
                    continue
                if (scope, srv_name) in seen_server_keys:
                    continue
                seen_server_keys.add((scope, srv_name))
                raw_server_specs.append((scope, plugin_dir, srv_name, srv_cfg, _display_path(manifest_path)))

        if plugins_dir is not None and plugins_dir.is_dir():
            for plugin in sorted(plugins_dir.iterdir()):
                if not (plugin.is_dir() or plugin.is_symlink()):
                    continue
                check_id(plugin.name, f"{agent_name}:plugins/{plugin.name}")
                if not plugin.is_dir():
                    continue
                is_dis = plugin.name in disabled_plugins or _plugin_manifest_disabled(plugin)
                pskills = plugin / "skills"
                if pskills.is_dir():
                    for child in sorted(pskills.iterdir()):
                        if child.is_dir() or child.is_symlink():
                            check_id(child.name, f"{agent_name}:plugins/{plugin.name}/skills/{child.name}")
                            sm = child / "SKILL.md"
                            if sm.is_file():
                                fm_name = parse_frontmatter(sm).get("name")
                                if fm_name:
                                    check_id(fm_name, f"{agent_name}:plugins/{plugin.name}/skills/{child.name}:name")
                if is_dis:
                    continue

                for manifest_name in ("skills.json", "rules.json"):
                    mfile = plugin / manifest_name
                    if not mfile.is_file():
                        continue
                    mdata, merr = _read_json_file(mfile)
                    if merr or not isinstance(mdata, dict):
                        continue
                    for item in mdata.get("entries", []) or []:
                        raw_rel = item.get("path", "") if isinstance(item, dict) else ""
                        if raw_rel:
                            check_id(raw_rel, f"{agent_name}:plugins/{plugin.name}/{manifest_name}", allow_slash=True)

                exp_path = plugin / expected_mcp
                exp_lexists = os.path.lexists(exp_path)
                exp_data: object | None = None
                exp_valid = False
                if exp_lexists and not exp_path.is_file():
                    add_finding("error", "mcp_manifest", f"{agent_name}:{plugin.name}", f"broken MCP manifest symlink: {expected_mcp}")
                    mcp_manifests.append({"plugin": plugin.name, "file": expected_mcp, "status": "broken_symlink"})
                elif exp_lexists:
                    exp_data, exp_err = _read_json_file(exp_path)
                    if exp_err:
                        add_finding("error", "mcp_manifest", f"{agent_name}:{plugin.name}", f"invalid JSON in {expected_mcp}: {exp_err}")
                        mcp_manifests.append({"plugin": plugin.name, "file": expected_mcp, "status": "invalid_json"})
                    else:
                        exp_valid = True
                        mcp_manifests.append({"plugin": plugin.name, "file": expected_mcp, "status": "ok"})
                        ingest_mcp_data(plugin.name, plugin, exp_data, exp_path)

                for alt_name in alt_mcp_files:
                    alt_path = plugin / alt_name
                    if not os.path.lexists(alt_path):
                        continue
                    if not alt_path.is_file():
                        add_finding("error", "mcp_manifest", f"{agent_name}:{plugin.name}", f"broken MCP manifest symlink: {alt_name}")
                        mcp_manifests.append({"plugin": plugin.name, "file": alt_name, "status": "broken_symlink"})
                        continue
                    alt_data, alt_err = _read_json_file(alt_path)
                    if alt_err:
                        add_finding("error", "mcp_manifest", f"{agent_name}:{plugin.name}", f"invalid JSON in {alt_name}: {alt_err}")
                        mcp_manifests.append({"plugin": plugin.name, "file": alt_name, "status": "invalid_json"})
                        continue
                    if not exp_lexists:
                        add_finding(
                            "warn",
                            "mcp_manifest",
                            f"{agent_name}:{plugin.name}",
                            f"MCP manifest mismatch: has {alt_name}, expected {expected_mcp} for {agent_name}",
                        )
                        mcp_manifests.append({"plugin": plugin.name, "file": alt_name, "status": "mismatch"})
                    elif exp_valid and os.path.realpath(alt_path) != os.path.realpath(exp_path) and alt_data != exp_data:
                        add_finding(
                            "warn",
                            "mcp_manifest",
                            f"{agent_name}:{plugin.name}",
                            f"MCP manifest drift: {alt_name} and {expected_mcp} differ",
                        )
                        mcp_manifests.append({"plugin": plugin.name, "file": alt_name, "status": "drift"})

        global_mcp_raw = str(cfg.get("mcp_config", ""))
        global_mcp_path: Path | None = None
        if global_mcp_raw:
            global_mcp_path = Path(global_mcp_raw).expanduser()
        elif kind == "jetski" and plugins_dir is not None:
            cand = plugins_dir.parent / expected_mcp
            if os.path.lexists(cand):
                global_mcp_path = cand
        if global_mcp_path is not None and os.path.lexists(global_mcp_path):
            if not global_mcp_path.is_file():
                add_finding("error", "mcp_manifest", f"{agent_name}:global", f"broken MCP manifest symlink: {_display_path(global_mcp_path)}")
            else:
                gdata, gerr = _read_json_file(global_mcp_path)
                if gerr:
                    add_finding("error", "mcp_manifest", f"{agent_name}:global", f"invalid JSON in {_display_path(global_mcp_path)}: {gerr}")
                else:
                    ingest_mcp_data("global", None, gdata, global_mcp_path)
        elif global_mcp_raw and global_mcp_path is not None:
            add_finding("warn", "mcp_manifest", f"{agent_name}:global", f"configured mcp_config not found: {_display_path(global_mcp_path)}")

        mcp_servers_out: list[dict[str, object]] = []
        live_schemas_by_id: dict[str, tuple[int, int]] = {}
        for scope, plugin_dir, srv_name, srv_cfg, manifest_disp in raw_server_specs:
            server_id = f"{scope}:{srv_name}"
            if srv_cfg.get("disabled") is True:
                is_remote = bool((srv_cfg.get("serverUrl") or srv_cfg.get("url")) and not srv_cfg.get("command"))
                mcp_servers_out.append({
                    "id": server_id,
                    "scope": scope,
                    "name": srv_name,
                    "manifest": manifest_disp,
                    "disabled": True,
                    "transport": "remote" if is_remote else "stdio",
                    "probe": "skipped (disabled)",
                })
                continue

            command = srv_cfg.get("command")
            remote_url = srv_cfg.get("serverUrl") or srv_cfg.get("url")
            if remote_url and not command:
                mcp_servers_out.append({
                    "id": server_id,
                    "scope": scope,
                    "name": srv_name,
                    "manifest": manifest_disp,
                    "transport": "remote",
                    "probe": "skipped (remote)",
                })
                continue
            if not isinstance(command, str) or not command.strip():
                add_finding("error", "mcp_manifest", f"{agent_name}:{server_id}", "MCP server missing 'command' or 'url'")
                continue

            is_approved = server_id in approved_mcp or (scope == "global" and srv_name in approved_mcp)
            resolved_cmd, display_cmd = _resolve_stdio_command(command, plugin_dir)
            cmd_ok = resolved_cmd is not None
            if not cmd_ok:
                add_finding(
                    "error",
                    "mcp_probe",
                    f"{agent_name}:{server_id}",
                    f"stdio command not found or not executable: {display_cmd}",
                )

            rec: dict[str, object] = {
                "id": server_id,
                "scope": scope,
                "name": srv_name,
                "manifest": manifest_disp,
                "transport": "stdio",
                "command": _display_path(Path(display_cmd)) if display_cmd.startswith("/") else display_cmd,
                "command_ok": cmd_ok,
                "approved": is_approved,
                "probe": "skipped (pass --probe-mcp)",
            }

            selected_for_probe = probe_mcp is not None and (
                not requested_mcp
                or server_id in requested_mcp
                or (scope == "global" and srv_name in requested_mcp)
            )
            if selected_for_probe:
                if server_id in requested_mcp:
                    matched_requested_mcp.add(server_id)
                if scope == "global" and srv_name in requested_mcp:
                    matched_requested_mcp.add(srv_name)
                if not is_approved:
                    rec["probe"] = "refused_unapproved"
                    total_refused += 1
                    add_finding(
                        "error",
                        "mcp_probe",
                        f"{agent_name}:{server_id}",
                        f"refused to spawn unapproved stdio MCP server; add {server_id!r} to [doctor].approved_mcp_servers",
                    )
                elif resolved_cmd is None:
                    rec["probe"] = "skipped (missing command)"
                else:
                    raw_args = srv_cfg.get("args", [])
                    args_list = [str(a) for a in raw_args] if isinstance(raw_args, list) else []
                    raw_env = srv_cfg.get("env", {})
                    env_dict = raw_env if isinstance(raw_env, dict) else {}
                    probe_res = _probe_mcp_stdio(resolved_cmd, args_list, env_dict, plugin_dir, mcp_timeout)
                    total_probed += 1
                    rec["probe"] = probe_res["probe"]
                    if "elapsed_ms" in probe_res:
                        rec["elapsed_ms"] = probe_res["elapsed_ms"]
                    if probe_res["probe"] == "ok":
                        ltc = probe_res.get("live_tool_count")
                        lsb = probe_res.get("live_schema_bytes")
                        if isinstance(ltc, int) and isinstance(lsb, int):
                            live_schemas_by_id[server_id] = (ltc, lsb)
                    else:
                        rec["error"] = probe_res.get("error", "probe failed")
                        add_finding("error", "mcp_probe", f"{agent_name}:{server_id}", str(rec["error"]))
            elif probe_mcp is not None:
                rec["probe"] = "skipped (not selected)"

            mcp_servers_out.append(rec)

        schema_dir_raw = str(cfg.get("mcp_schema_dir", ""))
        schema_dir = Path(schema_dir_raw).expanduser() if schema_dir_raw else None
        matched_cache_dirs: set[str] = set()
        mcp_token_rows: list[dict[str, object]] = []
        mcp_schema_bytes_total = 0
        mcp_tool_count_total = 0
        for rec in mcp_servers_out:
            if rec.get("disabled"):
                continue
            scope = str(rec["scope"])
            srv_name = str(rec["name"])
            server_id = str(rec["id"])
            cache_name = srv_name if scope == "global" else f"{scope}_{srv_name}"
            used_cache = False
            if schema_dir is not None and schema_dir.is_dir():
                cdir = schema_dir / cache_name
                if cdir.is_dir():
                    matched_cache_dirs.add(cache_name)
                    files = [f for f in sorted(cdir.glob("*.json")) if f.is_file()]
                    t_bytes = sum(f.stat().st_size for f in files)
                    t_count = len(files)
                    mcp_schema_bytes_total += t_bytes
                    mcp_tool_count_total += t_count
                    mcp_token_rows.append({
                        "id": server_id,
                        "tools": t_count,
                        "bytes": t_bytes,
                        "approx_tokens": round(t_bytes / 4),
                        "source": "cache",
                    })
                    used_cache = True
            if not used_cache and server_id in live_schemas_by_id:
                t_count, t_bytes = live_schemas_by_id[server_id]
                mcp_schema_bytes_total += t_bytes
                mcp_tool_count_total += t_count
                mcp_token_rows.append({
                    "id": server_id,
                    "tools": t_count,
                    "bytes": t_bytes,
                    "approx_tokens": round(t_bytes / 4),
                    "source": "probe",
                })
        mcp_token_rows.sort(key=lambda r: (-(r["bytes"] if isinstance(r["bytes"], int) else 0), str(r["id"])))

        unmatched_cache_dirs: list[str] = []
        if schema_dir is not None and schema_dir.is_dir():
            for child in sorted(schema_dir.iterdir()):
                if child.is_dir() and child.name not in matched_cache_dirs:
                    unmatched_cache_dirs.append(child.name)

        active_skill_dirs: list[Path] = []
        if skills_dir is not None or plugins_dir is not None:
            for hit in _scan_agent_live_skills(cfg).values():
                if not hit["plugin_disabled"] and not hit["via"]:
                    active_skill_dirs.append(hit["entry_dir"])
        rules_rows, scoped_rows = _collect_agent_rules(
            cfg, plugins_dir, disabled_plugins, path_prefixes, active_skill_dirs
        )

        ov_a = overlap_agents.get(agent_name, {})
        skills_tok = int(ov_a.get("active_config_approx_tokens", 0))
        skills_tr_tok = int(ov_a.get("active_transitive_approx_tokens", 0))
        rules_tok = round(sum(r["chars"] for r in rules_rows) / 4)
        scoped_tok = round(sum(r["chars"] for r in scoped_rows) / 4)
        mcp_tok = round(mcp_schema_bytes_total / 4)
        always_on_tok = skills_tok + skills_tr_tok + rules_tok
        total_tok = always_on_tok + mcp_tok

        budget_map = doctor_cfg.get("budget")
        budget_cfg = budget_map.get(agent_name, {}) if isinstance(budget_map, dict) else {}
        if not isinstance(budget_cfg, dict):
            budget_cfg = {}
        warn_always = budget_cfg.get("warn_always_on_tokens", cfg.get("warn_always_on_tokens"))
        warn_total = budget_cfg.get("warn_tokens", cfg.get("warn_tokens"))
        if isinstance(warn_always, (int, float)) and always_on_tok > warn_always:
            add_finding(
                "warn",
                "token_budget",
                f"{agent_name}:always_on",
                f"always-on tokens (~{always_on_tok}) exceed budget ({int(warn_always)})",
            )
        if isinstance(warn_total, (int, float)) and total_tok > warn_total:
            add_finding(
                "warn",
                "token_budget",
                f"{agent_name}:total",
                f"total tokens with MCP schemas (~{total_tok}) exceed budget ({int(warn_total)})",
            )

        agents_out[agent_name] = {
            "tokens": {
                "skills_tokens": skills_tok,
                "skills_transitive_tokens": skills_tr_tok,
                "rules_tokens": rules_tok,
                "always_on_tokens": always_on_tok,
                "mcp_schema_tokens": mcp_tok,
                "mcp_tool_count": mcp_tool_count_total,
                "total_with_mcp_schemas_tokens": total_tok,
                "scoped_rules_tokens": scoped_tok,
                "note": "MCP schema totals use cached or probed full schemas; hosts may lazy-load them.",
                "rules": rules_rows,
                "scoped_rules": scoped_rows,
                "mcp_servers": mcp_token_rows,
                "unmatched_schema_cache_dirs": unmatched_cache_dirs,
            },
            "mcp_manifests": mcp_manifests,
            "mcp_servers": mcp_servers_out,
        }

    for missing_req in sorted(requested_mcp - matched_requested_mcp):
        add_finding("error", "mcp_probe", missing_req, f"requested MCP server not found: {missing_req}")

    err_count = sum(1 for f in findings if f["severity"] == "error")
    warn_count = sum(1 for f in findings if f["severity"] == "warn")
    return {
        "today": today_date.isoformat(),
        "summary": {
            "errors": err_count,
            "warnings": warn_count,
            "ok": err_count == 0,
            "checked_agents": agent_names,
            "mcp_probed": total_probed,
            "mcp_refused": total_refused,
        },
        "findings": findings,
        "agents": agents_out,
        "review_after": review_rows,
    }


def print_doctor_report(report: dict, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(report, indent=2))
        return

    s = report["summary"]
    status = "OK" if s["ok"] else "FAILED"
    print(f"\n=== Skills Doctor ({report['today']}) [{status}] ===")
    print(
        f"  errors={s['errors']}  warnings={s['warnings']}  "
        f"agents={','.join(s['checked_agents']) or '(none)'}  "
        f"mcp_probed={s['mcp_probed']}  mcp_refused={s['mcp_refused']}"
    )

    print("\n=== Findings ===")
    if not report["findings"]:
        print("  (none)")
    for f in report["findings"]:
        print(f"  [{f['severity'].upper():<5}] {f['check']:<13} {f['target']}: {f['message']}")

    print("\n=== Prompt-Token Budget (approx. chars / 4) ===")
    for agent_name, adata in report["agents"].items():
        t = adata["tokens"]
        print(
            f"  agent[{agent_name}]: always_on=~{t['always_on_tokens']} tok "
            f"(skills=~{t['skills_tokens']} + transitive=~{t['skills_transitive_tokens']} "
            f"+ rules=~{t['rules_tokens']})  "
            f"mcp_schemas=~{t['mcp_schema_tokens']} tok ({t['mcp_tool_count']} tools)  "
            f"total=~{t['total_with_mcp_schemas_tokens']} tok  "
            f"scoped_gemini_md=~{t['scoped_rules_tokens']} tok"
        )
        if t["rules"]:
            top_r = ", ".join(f"{r['source']}=~{r['approx_tokens']}" for r in t["rules"][:5])
            print(f"    rules: {top_r}")
        if t["scoped_rules"]:
            top_s = ", ".join(f"{r['source']}=~{r['approx_tokens']}" for r in t["scoped_rules"][:5])
            print(f"    scoped GEMINI.md: {top_s}")
        if t["mcp_servers"]:
            top_m = ", ".join(
                f"{m['id']}=~{m['approx_tokens']} ({m['tools']}t)" for m in t["mcp_servers"][:6]
            )
            extra = f", +{len(t['mcp_servers']) - 6} more" if len(t["mcp_servers"]) > 6 else ""
            print(f"    mcp schemas (may lazy-load): {top_m}{extra}")
        if t["unmatched_schema_cache_dirs"]:
            dirs = ", ".join(t["unmatched_schema_cache_dirs"][:8])
            print(f"    unmatched schema cache dirs ({len(t['unmatched_schema_cache_dirs'])}): {dirs}")

    print("\n=== MCP Servers ===")
    any_srv = False
    for agent_name, adata in report["agents"].items():
        for srv in adata["mcp_servers"]:
            any_srv = True
            appr = ""
            if srv.get("transport") == "stdio" and not srv.get("disabled"):
                appr = " [approved]" if srv.get("approved") else " [unapproved]"
            print(f"  - {agent_name}:{srv['id']} ({srv['transport']}{appr}) -> {srv['probe']}")
    if not any_srv:
        print("  (none)")

    print("\n=== Review-After Dates ===")
    if not report["review_after"]:
        print("  (none)")
    for r in report["review_after"]:
        days = r["days_remaining"]
        if isinstance(days, int) and days > 0:
            when = f"in {days}d"
        elif isinstance(days, int) and days < 0:
            when = f"{-days}d overdue"
        elif days == 0:
            when = "due today"
        else:
            when = "invalid"
        note = f" — {r['note']}" if r.get("note") else ""
        print(f"  - [{r['status']:<9}] {r['kind']}:{r['name']}  {r['review_after']} ({when}){note}")
    print()


# ---------------------------------------------------------------------------

def main() -> int:
    global DRY_RUN, VERBOSE, QUIET_LOG
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument(
        "--clone-missing",
        action="store_true",
        help="git clone any [[source]] with repo+clone_to that is absent",
    )
    ap.add_argument(
        "--list-tiers",
        action="store_true",
        help="print resolved tier inventory and per-agent subscriptions, then exit",
    )
    ap.add_argument(
        "--overlaps",
        action="store_true",
        help="print read-only cross-tier overlap and unmanaged-drift report, then exit",
    )
    ap.add_argument(
        "--doctor",
        action="store_true",
        help="print read-only health, token-budget, expiry, MCP manifest, and path-safety report, then exit",
    )
    ap.add_argument(
        "--probe-mcp",
        nargs="*",
        default=None,
        metavar="SERVER_ID",
        help="with --doctor, probe approved stdio MCP servers (all if omitted, or listed <scope>:<name> IDs)",
    )
    ap.add_argument(
        "--mcp-timeout",
        type=float,
        default=5.0,
        help="per-server timeout in seconds for --probe-mcp (default: 5.0)",
    )
    ap.add_argument(
        "--json",
        action="store_true",
        help="emit JSON output for --overlaps or --doctor",
    )
    ap.add_argument(
        "--agents",
        default="",
        help="comma-separated agent names to sync (e.g. jetski,cloudcode,claude); runs even if opt-in",
    )
    ap.add_argument(
        "--tiers",
        default="",
        help="comma-separated tier override for this run (subset of zeroasterisk,opm,work)",
    )
    args = ap.parse_args()
    DRY_RUN, VERBOSE = args.dry_run, args.verbose
    QUIET_LOG = bool((args.overlaps or args.doctor) and (args.json or not args.verbose))

    if not REGISTRY_FILE.is_file():
        QUIET_LOG = False
        log(f"ERROR: {REGISTRY_FILE} not found")
        return 1
    registry = load_registry()

    targets = DEFAULT_TARGETS | registry.get("targets", {})
    local_catalog_dir = Path(targets["local_catalog_dir"]).expanduser()
    host = registry.get("host", {"displayName": "Skills Registry"})
    overrides = registry.get("skill", {})
    overlaps_cfg = registry.get("overlaps", {})
    sources = registry.get("source", [])

    skills: list[dict] = []
    inactive_paths: list[Path] = []
    for source in sources:
        if args.clone_missing and source.get("sync", True):
            clone_missing(source)
        skills.extend(discover(source, overrides, inactive_out=inactive_paths))

    synced_sources = [s for s in sources if s.get("sync", True)]
    synced_skills = [s for s in skills if s["source"].get("sync", True)]
    observed_count = len(skills) - len(synced_skills)
    inactive_keys = {_real_path_key(p) for p in inactive_paths}

    agents_cfg = default_agents_config(targets)
    for name, cfg in registry.get("agents", {}).items():
        agents_cfg[name] = agents_cfg.get(name, {}) | cfg
    register_managed_roots(synced_sources, agents_cfg)

    obs_note = f" (+{observed_count} observe-only)" if observed_count else ""
    log(
        f"{len(synced_skills)} active skill(s) resolved{obs_note} "
        f"across {len({s['tier'] for s in skills})} tier(s)"
    )

    if args.list_tiers:
        print_tier_report(skills, agents_cfg)
        return 0

    if args.overlaps:
        report = collect_overlap_report(
            skills,
            agents_cfg,
            overlaps_cfg=overlaps_cfg,
            inactive_keys=inactive_keys,
        )
        print_overlap_report(report, as_json=args.json)
        return 0

    if args.doctor:
        doc_agents = (
            [a.strip() for a in args.agents.split(",") if a.strip()]
            if args.agents
            else None
        )
        if doc_agents:
            for agent_name in doc_agents:
                if agent_name not in agents_cfg:
                    QUIET_LOG = False
                    log(f"ERROR: unknown agent {agent_name!r} (known: {', '.join(agents_cfg)})")
                    return 1
        report = collect_doctor_report(
            registry,
            skills,
            agents_cfg,
            selected_agents=doc_agents,
            inactive_keys=inactive_keys,
            probe_mcp=args.probe_mcp,
            mcp_timeout=args.mcp_timeout,
        )
        print_doctor_report(report, as_json=args.json)
        return 1 if report["summary"]["errors"] else 0

    selected_agents = (
        [a.strip() for a in args.agents.split(",") if a.strip()]
        if args.agents
        else [name for name, cfg in agents_cfg.items() if cfg.get("enabled", False)]
    )
    tier_override = [t.strip() for t in args.tiers.split(",") if t.strip()] if args.tiers else None

    for agent_name in selected_agents:
        if agent_name not in agents_cfg:
            log(f"ERROR: unknown agent {agent_name!r} (known: {', '.join(agents_cfg)})")
            return 1
        cfg = dict(agents_cfg[agent_name])
        if tier_override is not None:
            cfg["tiers"] = tier_override

        kind = cfg.get("kind", "symlink-dir")
        if kind == "jetski":
            sync_jetski(agent_name, cfg, synced_skills)
        elif kind == "cloudcode":
            sync_cloudcode(agent_name, cfg, synced_skills)
        elif kind == "symlink-dir":
            sync_generic_agent(agent_name, cfg, synced_skills)
        else:
            log(f"ERROR: unsupported agent kind {kind!r} for {agent_name}")
            return 1

    # Write catalogs on full runs (skip rewriting repo catalogs when --agents/--tiers scoped)
    if not args.agents and tier_override is None:
        write_catalogs(host, synced_sources, synced_skills, local_catalog_dir)

    log("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
