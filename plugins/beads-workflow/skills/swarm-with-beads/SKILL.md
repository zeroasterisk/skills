---
name: swarm-with-beads
description: Configure, pre-flight, and orchestrate multi-wave Antigravity /swarm runs backed by Beads (bd) in Dolt server mode. Enforces single-server unsandboxed zsh-safe bd_repo wrappers, .beads/ single-writer hygiene, disjoint file ownership across parallel waves, Option A self-closing leaf tasks with a dedicated verifier gate, parked-author bug loops, and prompt-timeout recovery. Use when preparing a repo for /swarm + bd, writing a Swarm + Beads AGENTS.md protocol, planning conflict-free waves, or briefing swarm authors and verifiers.
license: Apache-2.0
compatibility: Requires Antigravity (/swarm), the bd (beads) CLI in Dolt server mode, git, and POSIX sh / python3.
metadata:
  author: ghchinoy
  version: "1.0.0"
---

# Antigravity `/swarm` + Beads (`bd`) Orchestration

Pair Antigravity's `/swarm` multi-agent message board with Beads (`bd` on Dolt server mode) so parallel agents execute cleanly on a shared codebase without Dolt lock cascades, `.beads/` merge conflicts, or silent worktree drift.

This skill completes the `beads-workflow` triad:
- **Plan:** Use `grill-with-beads` to stress-test an epic and break it into tracked `bd` tasks with dependencies.
- **Execute:** Use `swarm-with-beads` (this skill) to pre-flight the repo, wire the `AGENTS.md` protocol, plan conflict-free waves, and brief authors and `verifier`.
- **Recover:** Use `bd-dolt-troubleshooter` if Dolt server locks, schema skew, or corrupt backups need repair.

---

## When to Pick `/swarm` + `bd` Over Alternatives

Antigravity ships four multi-agent patterns. Choose the lightest mechanism that fits your Beads workflow:

| Pattern | Best fit with Beads (`bd`) | Key limitation for `bd` epics |
|---|---|---|
| **Subagents** | Quick research, code review, or 1–2 small `bd` tasks inside one turn. | No peer-to-peer message board; everything funnels through the parent turn. |
| **`/boost`** | Deep planning, architectural stress-testing, or tricky single-repo debugging (great alongside `grill-with-beads`). | Single-thread focus rather than parallel branch/worktree fan-out. |
| **`/swarm`** *(this skill)* | Multi-wave `bd` epics with 3+ parallel tasks, custom per-worker briefs, `bd_repo` wrappers, and intentional per-worker model pinning inside the canonical repo. | Requires pre-flighted Dolt server mode, disjoint file ownership, and a Coordinator to merge waves. |
| **`/teamwork`** | Greenfield builds or isolated prototypes where fixed built-in roles work out of the box. | Runs in a separate `~/teamwork_projects/` directory and **cannot** inject custom per-worker `bd_repo` instructions or pin specific model names per subagent. |

---

## Workflow Overview

```
1. Pre-Flight  -->  2. Install AGENTS.md Protocol  -->  3. Wave Planning & Model Routing
       |                                                              |
       v                                                              v
   Fix Dolt/git           Commit AGENTS.md to main        4. Parallel Waves + Verifier Gate
                                                                      |
                                                                      v
                                                          5. Coordinator Closeout & Sync
```

### Step 1: Pre-Flight the Repository (Read-Only)

Run the bundled pre-flight script from the canonical repository root before launching `/swarm`:

```bash
./scripts/preflight_swarm_beads.sh
```

For structured machine-readable output (recommended when invoked by an agent):

```bash
./scripts/preflight_swarm_beads.sh --json
```

`scripts/preflight_swarm_beads.sh` verifies seven prerequisites without mutating the repo:
1. Canonical git repository root and working-tree status.
2. `.beads/metadata.json` is configured with `"dolt_mode": "server"`.
3. `.beads/.gitignore` ignores `dolt/`, `dolt-server.*`, and `*.lock`, and none of those runtime files or `.beads/backup/*` are git-tracked.
4. The canonical `dolt sql-server` is actually running (checks `bd dolt status` stdout explicitly for `Dolt server: running`, because `bd dolt status` exits `0` even when stopped) and `.beads/dolt-server.port` exists.
5. `AGENTS.md` exists, contains Swarm + Beads protocol markers (`BEADS_ACTOR`, `BEADS_DOLT_AUTO_START`, unsandboxed `bd`), is committed to `HEAD` (so `workspace: "share"` worktrees inherit it), and stays safely under the 24 KB rule limit (target ~10 KB).
6. `.beads/config.yaml` has no leftover commented `# remote:` stub or uncommitted `.beads/` drift.
7. `bd ready --json` succeeds and reports ready leaf tasks.

If the Dolt server is stopped, start it from an **unsandboxed** host shell with proxy env vars stripped so Dolt remotes never inherit a dead ephemeral sandbox proxy port:

```bash
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy bd dolt start
```

If lock contention or an orphaned server blocks startup, switch to `bd-dolt-troubleshooter` (`find-dolt-server.sh` → targeted stop → clear stale runtime files → `bd dolt start`).

### Step 2: Install and Commit the `AGENTS.md` Protocol

Copy the `§0 Coordinator Startup Checklist` and `Swarm + Beads (bd) Protocol` snippet from `references/brief-templates.md` into the repo's root `AGENTS.md`, fill in `<CANONICAL_REPO_PATH>` and the project's exact Build/Test/Lint/UI gates, and **commit `AGENTS.md` to `main` before starting `/swarm`**.

Because Antigravity auto-loads `AGENTS.md` for every worker, committing it upfront ensures:
- Every `workspace: "share"` worktree inherits the exact protocol and acceptance bar automatically.
- Individual worker briefs stay concise and focused on task IDs, owned file paths, and wave handoffs.
- Even a bare `/swarm` invocation boots cleanly via the `§0 Coordinator Startup Checklist`.

### Step 3: Enforce the Six Core Rules

Every `/swarm` + `bd` run depends on six non-negotiable invariants:

1. **Single Dolt Server Topology + Unsandboxed `zsh`-Safe `bd_repo` Wrapper:**
   - `.beads/dolt/` and `.beads/dolt-server.port` are gitignored and exist **only** in the canonical repo root.
   - Even with `dolt.auto-start: false` and `BEADS_DOLT_AUTO_START=false`, a sandboxed `bd` call receives `EPERM` when probing the host Dolt PID, treats it as stale, deletes `.beads/dolt-server.pid`/`.port`, and triggers `database "dolt" is locked by another dolt process` across sibling workers.
   - Every agent MUST run `bd` **unsandboxed** (`BypassSandbox: true`) using a shell function (never `BD="bd -C ..."`, which breaks in macOS `zsh` because `zsh` does not word-split `$BD`) and dynamic port resolution:
     ```bash
     export BEADS_ACTOR="swarm:<roster-name>"
     export BEADS_DOLT_AUTO_START=false
     export BEADS_DOLT_SERVER_PORT="$(cat /abs/path/to/canonical-repo/.beads/dolt-server.port)"
     bd_repo() { bd -C /abs/path/to/canonical-repo "$@"; }
     ```
   - Never run bare `bd` inside a worktree, never start a second `dolt sql-server`, and never write `bd dolt status || bd dolt start` (`bd dolt status` always exits `0`).

2. **Single-Writer Rule for `.beads/` (Coordinator-Only Export & Sync):**
   - Workers mutate the live Dolt DB via `bd_repo` only and **never modify, stage, or commit `.beads/` files**.
   - Keep `bd sync` (including dual-remote sync like `bd sync && bd sync --remote beads-run`) and `bd export -o .beads/issues.jsonl` strictly on the Coordinator at merge / wave checkpoints. Running `bd sync` inside leaf workers requires unsandboxed network access and causes unattended permission-prompt timeouts that stall workers right before posting `[done]`.

3. **Option A Task Lifecycle (Self-Closing Leaf Tasks + Verifier Gate + Coordinator-Only Epic Closure):**
   - **Author workers (`workspace: "share"`):** `bd_repo show <id>` → `bd_repo comments <id>` → `bd_repo update <id> --claim` → implement strictly inside owned paths → run local gates → commit cleanly (excluding `.beads/`) → post completion comment (branch, SHA, changed files, exact commands passed) → `bd_repo close <id> --reason "..."` → `@coordinator [done]`.
   - **Multi-wave tasks:** When one `bd` issue spans Wave 1 (core) and Wave 2 (wiring/UI), Wave 1 claims and posts a progress comment (leaving it `in_progress`) and the Wave 2 brief explicitly names the worker responsible for closing the issue once end-to-end wiring passes.
   - **`verifier` (`workspace: "inherit"`, `BEADS_ACTOR="swarm:verifier"`):** Runs full repo build/test/race/lint/UI gates AND an explicit **API ↔ UI Contract Check** (HTTP routes, methods, JSON keys, DOM events) on the merged canonical tree. Files blocking P1 bugs (`--parent <epic-id> --deps "blocks:<epic-id>" -t bug -p 1`) and `@mentions` the parked author directly, or posts sign-off on `<epic-id>` and pings `@coordinator`.
   - **Coordinator (`workspace: "inherit"`):** Only agent that merges branches, exports/syncs `.beads/`, and closes parent epics (only after `verifier` sign-off).

4. **Strictly Disjoint File Ownership, Wave Splitting & Boundary Files:**
   - Group `bd ready --json` tasks into waves where no two concurrent authors touch the same file:
     - **Wave 1:** Independent core packages, schemas, storage, and pure logic.
     - **Wave 2:** Thin CLI/HTTP/UI wiring (one dedicated owner per shared hub file such as `server.go`, `cmd/`, or root router).
     - **Wave 3:** `verifier` on the merged canonical tree.
   - Design out boundary-file conflicts upfront: pre-add shared `go.mod`/`go.sum` dependencies or resolve cleanly on merge; assign generated/embedded assets (e.g., `web/dist/index.html`, `embed.go`, `Makefile`) to a single owner and forbid sibling workers from staging them.
   - **Multi-root sessions:** If `workspace: "share"` creates worktrees for multiple active workspaces, name the single owned repo copy in each brief and forbid touching sibling worktrees. If `workspace: "share"` fails (`failed to share every workspace`), fall back cleanly to `workspace: "inherit"` with disjoint paths and **Coordinator-only commits** (forbid authors from running `git add`/`git commit` to avoid `.git/index.lock` races).

5. **Dual-Channel Communication & Sequence-Number Handoffs:**
   - Updating `bd` alone does not wake a sleeping swarm member; posting only on the board leaves no durable audit trail. Every handoff updates **both** `bd` and the swarm board (`@coordinator`, `@verifier`, `@<worker>`).
   - Require Wave 1 authors to include exact exported function signatures and JSON field names in their `[done]` post. In Wave 2 briefs, reference `read_board{seqs:[...]}` directly instead of summarizing signatures by hand.

6. **Parked Authors, Prompt-Timeout Recovery & Swarm Hygiene:**
   - **Keep final-wave authors parked (`waiting`)** until `verifier` signs off (`waiting` costs zero tokens). That enables direct `@verifier <-> @author` fix loops without spawning cold replacement workers.
   - **Prompt-timeout fallback:** If an unsandboxed `bd_repo` call times out waiting for approval, the author commits cleanly on its branch and posts `@coordinator [done]` with task ID and SHA; the Coordinator closes the task with `BEADS_ACTOR="swarm:<worker>"` (satisfying `bd`'s assignee-equals-actor check without `--force`).
   - **Spot silent `waiting` workers early:** Check `swarm(action="status")` for `state: "waiting"` with no `last_post_seq`, inspect the worktree's `git log`, and recover with a single `@<worker>` ping.
   - **Swarm UI & `@monitor` hygiene:** Keep `<appData>/brain/<conversation-id>/.system_generated/swarm/plan.json` updated as waves shift; never kill `@monitor` between waves; finish with a single `[done] <summary>` post with **no `@mention`** so `@monitor` quiets cleanly, then kill finished workers after branches are landed.

### Step 4: Intentional Model Routing

At Coordinator startup, always query live model IDs before adding workers:

```text
swarm(action="models", all=true)
```

Route models by task profile rather than running every worker on one model:
- **Fast / workhorse Flash-tier models** (e.g., Gemini 4 Hydrogen, Claude Sonnet): Spec-complete, well-defined leaf packages, schemas, fixtures, straightforward CRUD endpoints, and isolated tests.
- **Reasoning / Pro-tier models** (e.g., Gemini 4 Carbon/Neon, Claude Opus): Exploratory spikes, architectural trade-offs, cross-module wiring, algorithmic work, complex state/UI components, Coordinator, and `verifier`.

Operational tips:
- Optionally tag `bd` leaf issues with `model:*` labels during epic planning (`grill-with-beads`) so routing intent lives in the issue graph before `/swarm` launches.
- Pin models explicitly via `swarm(action="add", ..., model="<id>")`.
- If a `waiting` worker hits quota or capacity limits mid-run, live-switch it with `swarm(action="model", name="<worker>", model="<new-id>")` to preserve its conversation instead of killing and re-briefing a cold replacement.

### Step 5: Coordinator Closeout

Only after `verifier` posts green sign-off on the merged canonical tree:
1. Close the parent epic in `bd` (`bd_repo close <epic-id> --reason "Verified by swarm:verifier; ..."`).
2. Rebuild/reinstall local binaries or restart daemons if applicable.
3. Export `.beads/issues.jsonl` (if tracked) and sync Dolt remotes (`bd sync`, plus any secondary remote such as `bd sync --remote beads-run`).
4. Post a single `[done] <summary>` on the swarm board with **no `@mention`**, then kill finished workers cleanly (`swarm(action="kill", ...)`).

---

## Bundled Scripts & Reference Guides

- `scripts/preflight_swarm_beads.sh` — Read-only pre-flight auditor (`--json` supported) checking Dolt server mode, `.beads/.gitignore` hygiene, live server status, `AGENTS.md` protocol presence & commit state, config stubs, and `bd ready --json`.
- `references/brief-templates.md` — Drop-in templates for `AGENTS.md` (`§0 Coordinator Startup Checklist` + protocol), Author Worker Briefs (`workspace: "share"` and `workspace: "inherit"` fallback), Verifier Brief (with API ↔ UI Contract Check), and Coordinator Closeout.
- `references/operational-playbooks.md` — Deep-dive recovery playbooks for sandboxed `EPERM` lock cascades, prompt-timeout recovery, silent `waiting` workers, boundary-file merges (`go.mod`, embedded assets), multi-root worktree guardrails, and dual-remote (`origin` + `beads-run`) sync gotchas.
