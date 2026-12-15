# Swarm + Beads (`bd`) Operational Playbooks & Recovery

Battle-tested failure modes and recovery procedures distilled from multi-wave `/swarm` + `bd` epics (including 4-slice, 21-task parallel runs).

---

## 1. Sandboxed `EPERM` Lock Cascades & Clean Dolt Server Start

### Symptom
Sibling workers fail with `database "dolt" is locked by another dolt process`, or `.beads/dolt-server.pid` and `.beads/dolt-server.port` disappear mid-run.

### Root Cause
Even when `dolt.auto-start: false` is set in `.beads/config.yaml` and `BEADS_DOLT_AUTO_START=false` is exported, **any** `bd` invocation inside a restricted sandbox receives `EPERM` when probing the host Dolt PID, treats the server as dead, deletes `.beads/dolt-server.pid`/`.port`, and breaks connection discovery for every worker in the swarm.

### Prevention & Recovery
1. Every agent invokes `bd` with `BypassSandbox: true`, dynamic port resolution, and a `zsh`-safe wrapper function:
   ```bash
   export BEADS_ACTOR="swarm:<roster-name>"
   export BEADS_DOLT_AUTO_START=false
   export BEADS_DOLT_SERVER_PORT="$(cat /abs/path/to/canonical-repo/.beads/dolt-server.port)"
   bd_repo() { bd -C /abs/path/to/canonical-repo "$@"; }
   ```
   Never use `BD="bd -C /path"` — macOS `zsh` does not word-split `$BD`, causing `command not found`.
2. Never check liveness with `bd dolt status || bd dolt start` — `bd dolt status` **always exits `0`** even when the server is stopped. Always check stdout explicitly for `Dolt server: running`.
3. When starting or restarting `dolt sql-server`, strip proxy environment variables so Dolt remotes never inherit a dead ephemeral sandbox proxy port:
   ```bash
   env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy bd dolt start
   ```
4. If an orphaned server holds the `.beads/dolt/` lock, use `bd-dolt-troubleshooter`'s `find-dolt-server.sh` to isolate and stop **only** this repo's PID, clear `.beads/dolt-server*`, and start cleanly with proxy vars unset.

---

## 2. Unattended Worker Prompt-Timeout Recovery & Silent `waiting` Workers

### Symptom
A worker finishes coding and commits on its branch, then stalls before closing its `bd` issue or posting `@coordinator [done]`. `swarm(action="status")` shows `state: "waiting"` with no `last_post_seq`.

### Root Cause
Unsandboxed `bd` or `bd sync` calls may trigger permission prompts that time out during unattended runs.

### Prevention & Recovery
1. **Reserve `bd sync` strictly for the Coordinator** at wave/epic checkpoints; leaf workers only mutate local Dolt state via `bd_repo`.
2. **Explicit prompt-timeout fallback in every Author Brief:** Tell workers that if an unsandboxed `bd_repo` call times out awaiting approval, they should commit cleanly on their branch and post `@coordinator [done]` with task ID and commit SHA.
3. **Coordinator close on behalf of worker without `--force`:** Satisfy `bd`'s assignee-equals-actor guard cleanly by matching the worker's actor:
   ```bash
   BEADS_ACTOR="swarm:<worker-name>" bd -C /abs/path/to/canonical-repo close <issue-id> --reason "Verified on branch <branch> (<sha>)"
   ```
4. **Early silent-worker detection:** Periodically check `swarm(action="status")`. Any worker in `state: "waiting"` with no `last_post_seq` whose worktree already has commits in `git log` can be recovered immediately with a single `@<worker>` ping rather than waiting for `@monitor`.

---

## 3. Multi-Workspace Sessions (`workspace: "share"` Fallback & Multi-Root Guardrails)

### Case A: `workspace: "share"` Fails (`failed to share every workspace`)
Occurs when the active conversation has multiple open workspaces and at least one is not a shareable git repository.
- **Playbook:** Switch workers to `workspace: "inherit"` while preserving **strictly disjoint owned file paths**, and forbid authors from running `git add` / `git commit` (prevents `.git/index.lock` races). The Coordinator commits the unified wave once `verifier` signs off. Use the `workspace: "inherit"` template in `references/brief-templates.md`.

### Case B: Multi-Root `workspace: "share"` Succeeds
Antigravity creates worktrees for **every** active workspace in the session.
- **Playbook:** Explicitly name the single owned repository worktree in each worker brief and forbid editing sibling workspace worktrees.

---

## 4. Boundary-File Merge Strategies

Even with strictly disjoint feature ownership, two shared boundary categories recur in parallel waves:

1. **Shared `go.mod` / `go.sum` (or `package.json` / lockfile) edits:**
   - *Best:* Pre-add known slice dependencies in a tiny prep commit before launching the wave.
   - *At merge:* Resolve deterministically rather than hand-merging hashes:
     ```bash
     git checkout --ours go.mod go.sum
     go get <sibling-branch-new-deps>
     go mod tidy
     ```
2. **Generated / Embedded Assets (`web/dist/index.html`, `web/embed.go`, `Makefile`):**
   - Assign `embed.go`, `embed_test.go`, `Makefile`, and generated placeholder `web/dist/index.html` strictly to the backend/server worker.
   - Instruct the frontend worker (`web/src/**`, `web/package.json`) **not** to stage or commit `web/dist/index.html`. Rebuild assets cleanly at the Coordinator merge checkpoint.

---

## 5. Cross-Wave Handoffs & Multi-Wave Task Closure

1. **Sequence-Number Handoffs (`read_board{seqs:[...]}`):**
   - Require Wave 1 authors to paste exact exported function signatures, CLI flag names, and JSON field keys in their `@coordinator [done]` post.
   - In Wave 2 briefs, point wiring/UI authors directly to `read_board{seqs:[5,6,7]}` instead of re-summarizing APIs in the brief (eliminates transcription drift and saves coordinator tokens).
2. **Explicit Multi-Wave Closure Ownership:**
   - If a single `bd` task spans Wave 1 (core engine) and Wave 2 (CLI/HTTP/UI wiring), tell Wave 1 to `--claim` and post a progress comment while leaving the task `in_progress`, and explicitly name the Wave 2 worker that owns `bd_repo close <id>` once end-to-end integration passes.

---

## 6. Direct `@verifier <-> @author` Bug Loops & Contract Checks

1. **Keep Authors Parked (`waiting`):** Do not kill the final wave's authors before `verifier` runs. A `waiting` worker consumes zero tokens and holds full context of its changes.
2. **API ↔ UI Contract Review:** Unit tests and linters frequently pass (`0 issues`) while cross-boundary wiring breaks silently (e.g., an emitted custom DOM event with no parent listener, or a `POST` overwriting fields a `PUT` endpoint preserves). Always include an explicit **API ↔ UI Contract Check** in the `verifier` brief.
3. **Direct Fix Routing:** When `verifier` finds a defect, it files a blocking P1 bug (`--parent <epic-id> --deps "blocks:<epic-id>" -t bug -p 1`) and `@mentions` the responsible parked author directly with `file:line` details. The author fixes, closes the bug, and hands directly back to `@verifier`, keeping the Coordinator out of the hot loop until green sign-off.

---

## 7. Dual-Remote Sync (`origin` + `beads-run`) Gotchas

- **`bd dolt remote` auto-commits:** `bd dolt remote remove` and `bd dolt remote add` automatically create git commits (sweeping anything currently staged!) and leave a commented `# remote:` stub in `.beads/config.yaml`. Always start from a clean git index, remove stray `# remote:` comments, and inspect `git log` / squash stray `bd:` auto-commits before merging or pushing.
- **GCS Bucket Prefix Discovery:** `beads-run` discovers projects strictly by GCS bucket prefix (`gs://<bucket>/remote/<projectID>/manifest`), independent of the local Dolt remote alias name.
- **Run dual sync on the Coordinator only:** `bd sync && bd sync --remote beads-run` at wave/epic closeout.

---

## 8. Swarm UI Overview (`plan.json`) & `@monitor` Hygiene

- **Maintain `plan.json`:** Write `<appData>/brain/<conversation-id>/.system_generated/swarm/plan.json` at swarm start and update it as waves advance so the Swarm UI Overview reflects live groups and tasks.
- **Never kill `@monitor` between waves:** Let `@monitor` stay alive through the full run. When reporting epic completion, post a single `[done] <summary>` message with **no `@mention`** so `@monitor` goes quiet cleanly.
- **Prune idle workers by wave:** Kill Wave 1 authors once Wave 2 begins (and branches are merged); kill Wave 2 authors and `verifier` only after `verifier` sign-off and epic closure.
