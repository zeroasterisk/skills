#!/usr/bin/env bash
# Antigravity /swarm + Beads (bd) Pre-Flight Checker
#
# Read-only diagnostic verifying that a repository is ready for multi-wave
# Antigravity /swarm execution backed by Beads (bd) in Dolt server mode.
#
# Checks:
#   1. Canonical git repo root, branch, and working-tree cleanliness
#   2. .beads/metadata.json configured for dolt_mode: "server"
#   3. .beads/.gitignore covers dolt/, dolt-server.*, *.lock & none are tracked
#   4. Canonical dolt sql-server is actually running (checks stdout explicitly;
#      never relies on `bd dolt status` exit code, which is always 0)
#   5. AGENTS.md exists, includes Swarm + Beads protocol markers, is committed
#      to HEAD (so workspace:"share" worktrees inherit it), and is < 24 KB
#   6. .beads/config.yaml has no stray "# remote:" stub or uncommitted .beads/
#   7. bd ready --json succeeds and summarizes ready tasks
#
# Usage:
#   ./scripts/preflight_swarm_beads.sh [--json] [path-to-repo-root]

set -euo pipefail

JSON_MODE=0
REPO="."

for arg in "$@"; do
  case "$arg" in
    --json) JSON_MODE=1 ;;
    -h|--help)
      sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) REPO="$arg" ;;
  esac
done

if [ ! -d "$REPO" ]; then
  echo "Error: directory not found: $REPO" >&2
  exit 2
fi

REPO_ABS="$(cd "$REPO" && pwd)"

python3 - "$REPO_ABS" "$JSON_MODE" <<'PYEOF'
import json
import os
import re
import shutil
import subprocess
import sys

repo_arg = sys.argv[1]
json_mode = sys.argv[2] == "1"

checks = []


def add_check(check_id, status, summary, details=None, fix=None):
    item = {
        "id": check_id,
        "status": status,  # PASS | WARN | FAIL
        "summary": summary,
    }
    if details is not None:
        item["details"] = details
    if fix:
        item["fix"] = fix
    checks.append(item)


def run_cmd(cmd, cwd):
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"command timed out: {' '.join(cmd)}"


# 1. Canonical git repository check
rc, out, err = run_cmd(["git", "rev-parse", "--show-toplevel"], repo_arg)
if rc != 0:
    add_check(
        "git_repo",
        "FAIL",
        f"Not a git repository: {repo_arg}",
        {"stderr": err.strip()},
        "Run from inside a git repository root or pass the canonical repo path.",
    )
    repo_root = repo_arg
else:
    repo_root = os.path.realpath(out.strip())
    _, branch_out, _ = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_root)
    _, status_out, _ = run_cmd(["git", "status", "--porcelain"], repo_root)
    dirty_lines = [line for line in status_out.splitlines() if line.strip()]
    branch = branch_out.strip() or "HEAD"
    if dirty_lines:
        add_check(
            "git_repo",
            "WARN",
            f"Git repo on '{branch}' has {len(dirty_lines)} uncommitted change(s)",
            {"canonical_root": repo_root, "branch": branch, "dirty_count": len(dirty_lines)},
            "Commit or stash pending edits before spawning workspace:'share' worktrees.",
        )
    else:
        add_check(
            "git_repo",
            "PASS",
            f"Clean git repo on '{branch}' ({repo_root})",
            {"canonical_root": repo_root, "branch": branch, "dirty_count": 0},
        )

# 2. .beads/metadata.json dolt_mode check
beads_dir = os.path.join(repo_root, ".beads")
metadata_path = os.path.join(beads_dir, "metadata.json")
dolt_mode = None
dolt_database = None

if not os.path.isdir(beads_dir):
    add_check(
        "beads_metadata",
        "FAIL",
        "Missing .beads/ directory",
        fix="Initialize Beads in Dolt server mode in the canonical repo root (bd init --server).",
    )
elif not os.path.isfile(metadata_path):
    add_check(
        "beads_metadata",
        "FAIL",
        "Missing .beads/metadata.json",
        fix="Initialize or repair Beads metadata (see bd-dolt-troubleshooter).",
    )
else:
    try:
        with open(metadata_path, "r", encoding="utf-8") as fh:
            meta = json.load(fh)
        dolt_mode = meta.get("dolt_mode")
        dolt_database = meta.get("dolt_database")
        if dolt_mode == "server":
            add_check(
                "beads_metadata",
                "PASS",
                f".beads/metadata.json uses dolt_mode='server' (database='{dolt_database or 'default'}')",
                {"dolt_mode": dolt_mode, "dolt_database": dolt_database},
            )
        else:
            add_check(
                "beads_metadata",
                "FAIL",
                f".beads/metadata.json has dolt_mode='{dolt_mode}' (expected 'server' for /swarm)",
                {"dolt_mode": dolt_mode, "dolt_database": dolt_database},
                "Switch Beads to Dolt server mode before parallel /swarm runs so workers share one server.",
            )
    except Exception as exc:
        add_check(
            "beads_metadata",
            "FAIL",
            f"Could not parse .beads/metadata.json: {exc}",
        )

# 3. .beads/.gitignore and git-tracked runtime files check
beads_gitignore = os.path.join(beads_dir, ".gitignore")
required_patterns = {
    "dolt/": [r"(^|/)dolt/?$"],
    "dolt-server.*": [r"dolt-server\.\*", r"dolt-server\.(pid|port|lock|log)"],
    "*.lock": [r"\*\.lock", r"dolt-server\.lock"],
}
missing_ignores = []
if os.path.isfile(beads_gitignore):
    with open(beads_gitignore, "r", encoding="utf-8") as fh:
        ignore_lines = [
            line.strip()
            for line in fh.read().splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    for label, regexes in required_patterns.items():
        if not any(any(re.search(rx, ln) for rx in regexes) for ln in ignore_lines):
            missing_ignores.append(label)
else:
    missing_ignores = list(required_patterns.keys())

tracked_runtime = []
if rc == 0:
    _, ls_out, _ = run_cmd(["git", "ls-files", ".beads"], repo_root)
    for path in ls_out.splitlines():
        if (
            path.startswith(".beads/dolt/")
            or path.startswith(".beads/backup/")
            or os.path.basename(path).startswith("dolt-server.")
            or path.endswith(".lock")
            or path.endswith(".beads-credential-key")
        ):
            tracked_runtime.append(path)

if tracked_runtime:
    add_check(
        "beads_gitignore",
        "FAIL",
        f"Runtime or sensitive .beads files are git-tracked ({len(tracked_runtime)} file(s))",
        {"tracked_runtime": tracked_runtime, "missing_ignores": missing_ignores},
        "Untrack with `git rm --cached <files>` and ignore dolt/, dolt-server.*, *.lock in .beads/.gitignore.",
    )
elif missing_ignores:
    add_check(
        "beads_gitignore",
        "WARN",
        f".beads/.gitignore missing recommended entries: {', '.join(missing_ignores)}",
        {"missing_ignores": missing_ignores},
        "Ensure .beads/.gitignore ignores dolt/, dolt-server.*, and *.lock.",
    )
else:
    add_check(
        "beads_gitignore",
        "PASS",
        ".beads/.gitignore covers dolt/, dolt-server.*, *.lock with 0 tracked runtime files",
    )

# 4. Canonical Dolt server running check (NEVER trust exit code of `bd dolt status`)
bd_bin = shutil.which("bd")
server_running = False
port_val = None
port_file = os.path.join(beads_dir, "dolt-server.port")

if not bd_bin:
    add_check(
        "dolt_server",
        "FAIL",
        "bd CLI not found in PATH",
        fix="Install bd (beads) and ensure it is available on PATH.",
    )
elif os.path.isdir(beads_dir):
    _, st_out, st_err = run_cmd([bd_bin, "-C", repo_root, "dolt", "status"], repo_root)
    combined_status = (st_out + "\n" + st_err).strip()
    server_running = "Dolt server: running" in combined_status
    if os.path.isfile(port_file):
        try:
            with open(port_file, "r", encoding="utf-8") as fh:
                port_val = fh.read().strip()
        except OSError:
            port_val = None

    if server_running and port_val:
        add_check(
            "dolt_server",
            "PASS",
            f"Canonical Dolt server is running (port {port_val})",
            {"port": port_val, "status_line": "Dolt server: running"},
        )
    elif server_running and not port_val:
        add_check(
            "dolt_server",
            "WARN",
            "Dolt server reports running, but .beads/dolt-server.port is missing or unreadable",
            {"output": combined_status},
            "Verify the server belongs to this repo (see bd-dolt-troubleshooter find-dolt-server.sh).",
        )
    else:
        add_check(
            "dolt_server",
            "FAIL",
            "Canonical Dolt server is NOT running (checked stdout; bd dolt status always exits 0)",
            {"output": combined_status},
            "Start unsandboxed with proxy vars unset: "
            "env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy bd dolt start",
        )
else:
    add_check("dolt_server", "FAIL", "Skipped Dolt server check (.beads/ missing)")

# 5. AGENTS.md protocol check
agents_md = os.path.join(repo_root, "AGENTS.md")
if not os.path.isfile(agents_md):
    add_check(
        "agents_md",
        "FAIL",
        "Missing root AGENTS.md",
        fix="Add the Swarm + Beads (bd) Protocol from references/brief-templates.md into AGENTS.md and commit it.",
    )
else:
    with open(agents_md, "r", encoding="utf-8", errors="replace") as fh:
        agents_text = fh.read()
    size_bytes = os.path.getsize(agents_md)
    markers = {
        "BEADS_ACTOR": "BEADS_ACTOR" in agents_text,
        "BEADS_DOLT_AUTO_START": "BEADS_DOLT_AUTO_START" in agents_text,
        "unsandboxed_bd": ("BypassSandbox" in agents_text) or ("unsandboxed" in agents_text.lower()),
        "single_writer_beads": (".beads/" in agents_text),
    }
    missing_markers = [k for k, present in markers.items() if not present]

    agents_uncommitted = False
    if rc == 0:
        _, a_st, _ = run_cmd(["git", "status", "--porcelain", "AGENTS.md"], repo_root)
        agents_uncommitted = bool(a_st.strip())

    if missing_markers:
        add_check(
            "agents_md",
            "FAIL",
            f"AGENTS.md ({size_bytes} B) is missing Swarm+Beads markers: {', '.join(missing_markers)}",
            {"size_bytes": size_bytes, "markers": markers, "uncommitted": agents_uncommitted},
            "Add the Swarm + Beads protocol snippet from references/brief-templates.md and commit AGENTS.md.",
        )
    elif size_bytes >= 24576:
        add_check(
            "agents_md",
            "WARN",
            f"AGENTS.md is {size_bytes} bytes (>= 24 KB rule limit); may be truncated for workers",
            {"size_bytes": size_bytes, "uncommitted": agents_uncommitted},
            "Trim AGENTS.md below ~10-16 KB so auto-loaded swarm rules stay intact.",
        )
    elif agents_uncommitted:
        add_check(
            "agents_md",
            "WARN",
            f"AGENTS.md ({size_bytes} B) has uncommitted changes; workspace:'share' worktrees won't inherit them",
            {"size_bytes": size_bytes, "uncommitted": True},
            "Commit AGENTS.md to your base branch before launching /swarm.",
        )
    else:
        add_check(
            "agents_md",
            "PASS",
            f"AGENTS.md committed ({size_bytes} B) with Swarm + Beads protocol markers",
            {"size_bytes": size_bytes, "uncommitted": False},
        )

# 6. .beads/config.yaml hygiene & uncommitted .beads/ check
config_yaml = os.path.join(beads_dir, "config.yaml")
stub_found = False
if os.path.isfile(config_yaml):
    with open(config_yaml, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if re.match(r"^\s*#\s*remote\s*:", line):
                stub_found = True
                break

dirty_beads = []
if rc == 0 and os.path.isdir(beads_dir):
    _, b_st, _ = run_cmd(["git", "status", "--porcelain", ".beads"], repo_root)
    dirty_beads = [ln for ln in b_st.splitlines() if ln.strip()]

if stub_found or dirty_beads:
    reasons = []
    if stub_found:
        reasons.append("commented '# remote:' stub in .beads/config.yaml")
    if dirty_beads:
        reasons.append(f"{len(dirty_beads)} uncommitted .beads/ file(s)")
    add_check(
        "beads_config_hygiene",
        "WARN",
        "Hygiene warning: " + "; ".join(reasons),
        {"commented_remote_stub": stub_found, "dirty_beads": dirty_beads},
        "Clean stray '# remote:' stubs and commit/export .beads/ cleanly before spawning workers.",
    )
else:
    add_check(
        "beads_config_hygiene",
        "PASS",
        ".beads/config.yaml and .beads/ working tree are clean",
    )

# 7. bd ready --json check
if bd_bin and server_running:
    env = os.environ.copy()
    env["BEADS_DOLT_AUTO_START"] = "false"
    if port_val:
        env["BEADS_DOLT_SERVER_PORT"] = port_val
    try:
        proc = subprocess.run(
            [bd_bin, "-C", repo_root, "ready", "--json"],
            cwd=repo_root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0:
            try:
                ready_items = json.loads(proc.stdout) if proc.stdout.strip() else []
                count = len(ready_items) if isinstance(ready_items, list) else 0
                sample_ids = [
                    item.get("id", "?")
                    for item in (ready_items[:8] if isinstance(ready_items, list) else [])
                    if isinstance(item, dict)
                ]
                status = "PASS" if count > 0 else "WARN"
                msg = (
                    f"bd ready returned {count} ready issue(s)"
                    + (f": {', '.join(sample_ids)}" if sample_ids else "")
                )
                add_check(
                    "beads_ready",
                    status,
                    msg,
                    {"ready_count": count, "sample_ids": sample_ids},
                    None if count > 0 else "Create or unblock leaf tasks in bd before starting /swarm.",
                )
            except json.JSONDecodeError as exc:
                add_check(
                    "beads_ready",
                    "WARN",
                    f"bd ready --json returned non-JSON output: {exc}",
                    {"stdout": proc.stdout[:300]},
                )
        else:
            add_check(
                "beads_ready",
                "FAIL",
                f"bd ready --json failed (exit {proc.returncode})",
                {"stderr": proc.stderr.strip()[:300]},
                "Run `bd dolt status` unsandboxed or diagnose with bd-dolt-troubleshooter.",
            )
    except subprocess.TimeoutExpired:
        add_check(
            "beads_ready",
            "FAIL",
            "bd ready --json timed out after 15s",
            fix="Check for Dolt lock contention with bd-dolt-troubleshooter.",
        )
else:
    add_check(
        "beads_ready",
        "WARN",
        "Skipped bd ready --json (Dolt server not running or bd missing)",
    )

fail_count = sum(1 for c in checks if c["status"] == "FAIL")
warn_count = sum(1 for c in checks if c["status"] == "WARN")
pass_count = sum(1 for c in checks if c["status"] == "PASS")
overall = "FAIL" if fail_count > 0 else ("WARN" if warn_count > 0 else "PASS")

result = {
    "repo_root": repo_root,
    "overall": overall,
    "counts": {"pass": pass_count, "warn": warn_count, "fail": fail_count},
    "checks": checks,
}

if json_mode:
    print(json.dumps(result, indent=2))
else:
    COLORS = {"PASS": "\033[1;32m", "WARN": "\033[1;33m", "FAIL": "\033[1;31m"}
    NC = "\033[0m"
    print(f"Swarm + Beads Pre-Flight: {repo_root}")
    print("-" * 64)
    for c in checks:
        st = c["status"]
        print(f"  {COLORS[st]}[{st}]{NC} {c['id']}: {c['summary']}")
        if c.get("fix"):
            print(f"         Fix: {c['fix']}")
    print("-" * 64)
    print(
        f"Overall: {COLORS[overall]}{overall}{NC} "
        f"({pass_count} pass, {warn_count} warn, {fail_count} fail)"
    )

sys.exit(1 if fail_count > 0 else 0)
PYEOF
