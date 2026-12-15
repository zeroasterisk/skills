# Swarm + Beads (`bd`) Drop-In Templates

Copy and customize these templates when setting up a repository for multi-wave Antigravity `/swarm` runs backed by Beads (`bd`).

---

## 1. `AGENTS.md` Snippet (Auto-Loaded by Coordinator & All Workers)

Keep `AGENTS.md` compact (~10 KB, comfortably below the 24 KB rule limit) and **commit it to `main` before starting `/swarm`** so every `workspace: "share"` worktree inherits it automatically.

```markdown
## §0 Coordinator Startup Checklist (`/swarm` + `bd`)

Before spawning any worker:
1. Run `swarm(action="models", all=true)` to verify exact model identifiers.
2. Verify canonical Dolt server is running (check stdout for `Dolt server: running`; `bd dolt status` always exits `0`).
3. Inspect `bd ready --json` (unsandboxed) and group leaf tasks into conflict-free waves with **strictly disjoint owned file paths**.
4. Write `<appData>/brain/<conversation-id>/.system_generated/swarm/plan.json` and update it as waves shift.
5. Route models intentionally: fast/focused model for spec-complete leaf tasks; stronger reasoning model for Coordinator, `verifier`, cross-module wiring, and complex UI.
6. Keep final-wave authors parked (`waiting`) until `verifier` signs off, then merge, close the epic, run `bd export` / `bd sync`, post a single `[done] <summary>` (no `@mention`), and kill finished workers.

## Swarm + Beads (`bd`) Protocol

When executing epics via `/swarm` with `bd`, all agents follow these rules:

1. **Single Dolt Server Topology (Always Unsandboxed, `zsh`-Safe):**
   - `.beads/dolt/` and `.beads/dolt-server.port` are gitignored and live **only** in the canonical repo root (`<CANONICAL_REPO_PATH>`).
   - Every agent MUST run `bd` **unsandboxed** (`BypassSandbox: true`) against the canonical root using a shell function (never `BD="..."`, which breaks word-splitting in `zsh`):
     ```bash
     export BEADS_ACTOR="swarm:<roster-name>"
     export BEADS_DOLT_AUTO_START=false
     export BEADS_DOLT_SERVER_PORT="$(cat <CANONICAL_REPO_PATH>/.beads/dolt-server.port)"
     bd_repo() { bd -C <CANONICAL_REPO_PATH> "$@"; }
     ```
   - Never run bare `bd` inside a `share`/`branch` worktree, never start a second `dolt sql-server`, and never run `bd` inside a sandbox (sandboxed `EPERM` probes delete `.beads/dolt-server.pid`/`.port` and lock out sibling workers).
2. **Task Lifecycle (Option A: Self-Closing Leaf Tasks + Verifier Gate):**
   - **Author workers (`workspace: "share"`):** Claim before coding (`bd_repo update <id> --claim`). File discovered bugs under `<epic-id>` with `--deps "discovered-from:<id>"`. When local gates pass, commit cleanly (excluding `.beads/`), comment branch/SHA/commands, close your leaf task (`bd_repo close <id> --reason "..."`), and `@coordinator [done]`.
   - **Prompt-timeout fallback:** If an unsandboxed `bd_repo` call times out waiting for approval, commit cleanly on your branch and post `@coordinator [done]` with the task ID and commit SHA so the Coordinator can close it under `BEADS_ACTOR="swarm:<roster-name>"`.
   - **Verifier (`workspace: "inherit"`, `BEADS_ACTOR="swarm:verifier"`):** Runs full repo gates plus an explicit API ↔ UI Contract Check on the merged canonical tree. Files blocking P1 bugs (`--deps "blocks:<epic-id>"`) and `@mentions` the responsible parked author, or comments sign-off on `<epic-id>` and `@coordinator`.
   - **Coordinator (`workspace: "inherit"`):** Dispatches waves with strictly disjoint owned paths, merges branches, triggers `verifier`, and is the only agent that closes parent epics.
3. **Single-Writer Rule for `.beads/` (Coordinator-Only Export & Sync):**
   - Workers MUST NOT modify, stage, or commit `.beads/` files, and MUST NOT run `bd sync` or `bd export`. Only the Coordinator exports `.beads/issues.jsonl` and runs `bd sync` at wave/epic checkpoints.
4. **Dual-Channel Etiquette:**
   - Swarm board = real-time wakeup (`@coordinator`, `@verifier`, `@<worker>`); `bd` = durable ledger. Update both on every handoff.
5. **Project Quality Gates:**
   - Replace with your repository's exact build, test, race, lint, and UI/CSP commands so authors and `verifier` share the exact same acceptance bar.
```

---

## 2. Author Worker Brief Template (`workspace: "share"` — Standard)

Use when `workspace: "share"` is available. Keep briefs short; `AGENTS.md` already carries the universal protocol.

```markdown
You are `<roster-name>` on the `<project>` swarm. Follow `AGENTS.md` in full.

## Identity & Beads Tracking (Run `bd` Unsandboxed)
- `export BEADS_ACTOR="swarm:<roster-name>"`
- `export BEADS_DOLT_AUTO_START=false`
- `export BEADS_DOLT_SERVER_PORT="$(cat <CANONICAL_REPO_PATH>/.beads/dolt-server.port)"`
- `bd_repo() { bd -C <CANONICAL_REPO_PATH> "$@"; }`
- Assigned issue: `<issue-id>` (parent epic: `<epic-id>`)
- Multi-wave closure ownership (if applicable): `<close on completion | leave in_progress for <wave-2-worker> to close>`

Start with:
1. `bd_repo show <issue-id>`
2. `bd_repo comments <issue-id>`
3. `bd_repo update <issue-id> --claim`
4. (Wave 2 only) Read Wave 1 canonical signatures via `read_board{seqs:[<seqs>]}`.

## Scope & Disjoint Owned Files
- Target repository worktree: `<repo-name>` only (do NOT touch sibling workspace worktrees if multiple repos are open).
- Spec/plan reference: `<doc-path>`
- Owned paths (create/edit ONLY these):
  - `<path-1>`
  - `<path-2>`
- Do NOT modify `.beads/`, generated embed outputs (`<e.g., web/dist/index.html>`), or files owned by sibling workers (`<list>`).

## Definition of Done (Option A)
1. Run and pass: `<exact verification commands>`
2. Commit cleanly on your branch (excluding `.beads/`).
3. File any discovered bugs under `<epic-id>` (`--deps "discovered-from:<issue-id>"`).
4. Comment on `<issue-id>` with branch, commit SHA, changed files, and exact commands passed.
5. Close `<issue-id>` (`bd_repo close <issue-id> --reason "Verified: <cmds>; branch <branch>"`) — or leave `in_progress` if Wave 2 owns closure.
6. Post `@coordinator [done]` on the swarm board including: task ID, branch, commit SHA, and (for Wave 1) exact exported function signatures and JSON field names.
   - If an unsandboxed `bd_repo` call times out awaiting approval, still commit cleanly and post `@coordinator [done]` with the task ID and SHA so Coordinator can close it.
```

---

## 3. Author Worker Brief Template (`workspace: "inherit"` — Multi-Workspace Fallback)

Use when `swarm(action="add", workspace="share")` fails because another active workspace in the conversation is not a shareable git repo.

```markdown
You are `<roster-name>` on the `<project>` swarm running in `workspace: "inherit"` (shared working tree). Follow `AGENTS.md` in full.

## Identity & Beads Tracking (Run `bd` Unsandboxed)
- `export BEADS_ACTOR="swarm:<roster-name>"`
- `export BEADS_DOLT_AUTO_START=false`
- `export BEADS_DOLT_SERVER_PORT="$(cat <CANONICAL_REPO_PATH>/.beads/dolt-server.port)"`
- `bd_repo() { bd -C <CANONICAL_REPO_PATH> "$@"; }`
- Assigned issue: `<issue-id>` (parent epic: `<epic-id>`)

Start with `bd_repo show <issue-id>`, `bd_repo comments <issue-id>`, and `bd_repo update <issue-id> --claim`.

## Scope & Disjoint Owned Files (NO GIT COMMITS)
- Owned paths (create/edit ONLY these):
  - `<path-1>`
  - `<path-2>`
- **CRITICAL (`workspace: "inherit"`):** Do NOT run `git add`, `git commit`, `git checkout`, or `git stash` (prevents `.git/index.lock` races across concurrent workers). The Coordinator commits the unified wave after `verifier` signs off.
- Do NOT touch `.beads/` or sibling workers' files (`<list>`).

## Definition of Done
1. Run and pass: `<exact verification commands>`
2. Leave your owned files clean and saved on disk (no git staging/commits).
3. Comment on `<issue-id>` with changed files and exact commands passed, and close `<issue-id>` (unless Wave 2 owns closure).
4. Post `@coordinator [done]` with task ID, changed files, and (for Wave 1) exact exported function signatures and JSON field names. Remain parked (`waiting`) in case `@verifier` assigns a targeted fix.
```

---

## 4. Verifier Brief Template (`workspace: "inherit"`)

```markdown
You are `verifier` on the `<project>` swarm. Follow `AGENTS.md` in full.

## Identity & Beads Tracking (Run `bd` Unsandboxed)
- `export BEADS_ACTOR="swarm:verifier"`
- `export BEADS_DOLT_AUTO_START=false`
- `export BEADS_DOLT_SERVER_PORT="$(cat <CANONICAL_REPO_PATH>/.beads/dolt-server.port)"`
- `bd_repo() { bd -C <CANONICAL_REPO_PATH> "$@"; }`

## Role & Gates
Verify the merged canonical tree after `@coordinator` lands a wave or epic (`<epic-id>`):
1. **Full Repository Gates:** Run all Build, Test (`-race`), Lint, and UI/CSP checks from `AGENTS.md`.
2. **API ↔ UI Contract Check:** Cross-check HTTP routes, HTTP methods (`POST` vs `PUT`/`PATCH`), JSON payload keys, CLI flags, and DOM custom-event names/listeners across backend handlers and frontend callers so silent cross-boundary mismatches cannot slip through passing unit tests.
3. **Architecture & Readability Review:** Inspect changed files for project invariants and `.beads/` hygiene (confirm no worker modified `.beads/`).
4. **If defects are found:**
   - File blocking P1 bug(s) in `bd`:
     `bd_repo create "<bug>" --parent <epic-id> --deps "blocks:<epic-id>" -t bug -p 1 -d "<file:line + reproduction>"`
   - `@mention` the responsible parked author directly (e.g., `@<author-worker>`) with exact `file:line` details and the new bug ID so they fix, close the bug, and hand straight back to `@verifier`.
   - Notify `@coordinator` only if a new worker is needed or a merge/escalation is required.
5. **If green:**
   - Post a sign-off comment on `<epic-id>` listing the exact verification commands passed.
   - Post `@coordinator [done]` confirming `<epic-id>` is cleared to close.
```

---

## 5. Coordinator Wave Closeout & Sync Snippet

Run on the canonical repo root (unsandboxed) only after `verifier` posts green sign-off:

```bash
export BEADS_ACTOR="swarm:coordinator"
export BEADS_DOLT_AUTO_START=false
export BEADS_DOLT_SERVER_PORT="$(cat .beads/dolt-server.port)"

# 1. Close parent epic
bd close <epic-id> --reason "Verified by swarm:verifier; all gates passed"

# 2. Export JSONL (if tracked in git) and sync Dolt remotes
bd export -o .beads/issues.jsonl
bd sync
# If federated with a secondary remote (e.g., beads-run):
# bd sync --remote beads-run

# 3. Verify clean git/beads state, then post single [done] (no @mention) and kill finished workers
git status
```
