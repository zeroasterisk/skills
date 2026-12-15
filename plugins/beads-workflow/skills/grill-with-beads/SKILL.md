---
name: grill-with-beads
description: Grilling session that explores the codebase first, interviews you one decision at a time via ask_question, and translates settled design decisions into tracked beads (bd) epics, mini-ADR tasks, and dependency graphs. Use when stress-testing a plan and turning it into an actionable bd work breakdown.
license: Apache-2.0
metadata:
  author: ghchinoy
  version: "1.1.0"
---

<what-to-do>

Interview the user relentlessly about every aspect of the plan until you reach a shared understanding and a concrete, executable `bd` work breakdown.

Follow these rules throughout the session:

1. **Explore the codebase and backlog first:** Before asking a question, check whether the answer already lives in the repository (source files, tests, configs, `AGENTS.md`) or in the existing `bd` backlog (`bd ready`, open epics/tasks). **Never ask the user a question the codebase can answer.**
2. **Walk the design tree one branch at a time:** Resolve upstream architectural decisions before drilling into downstream details. Ask **one question at a time** and wait for the answer before continuing.
3. **Use `ask_question` with a recommendation:** Prefer the `ask_question` tool for every design decision with concrete options, placing your recommended option first (prefixed with `(Recommended)`) and stating concise rationale. Use plain text only for trivial yes/no checks or truly free-form inputs.
4. **Persist settled decisions into `bd` without churn:** Create, update, and link `bd` issues once a branch has stabilized—either as each independent branch locks or in a confirmed write pass at the end when branches interact heavily—so downstream answers do not force rewriting half-baked tickets.

</what-to-do>

<supporting-info>

## Beads (`bd`) Issue Tracking Integration

### Dolt Server Mode Safety

Before running any `bd` command, check `AGENTS.md` or `.beads/metadata.json`. When the repository uses Dolt server mode (`"dolt_mode": "server"`):
- Run `bd` **unsandboxed** against the canonical repository root (never start a second `dolt sql-server`).
- Follow the repository's `bd_repo` wrapper if defined in `AGENTS.md`:
  ```bash
  export BEADS_DOLT_AUTO_START=false
  export BEADS_DOLT_SERVER_PORT="$(cat /abs/path/to/repo/.beads/dolt-server.port)"
  bd_repo() { bd -C /abs/path/to/repo "$@"; }
  ```

### Structuring Epics, Tasks, and Dependencies

1. **Connect to Existing Backlog:** Inspect open items first (`bd ready --json` or `bd list --status open`) so new tasks extend existing epics/issues instead of creating duplicates.
2. **Create Parent Epics & Child Tasks (`--parent`):**
   - For multi-task initiatives, create or reuse a parent Epic:
     ```bash
     bd create "<epic title>" -t epic -p 1 -d "<goal & scope>"
     ```
   - Attach granular leaf tasks to the Epic with `--parent`:
     ```bash
     bd create "<task title>" -t task -p 1 --parent <epic-id> -d "<mini-ADR description>"
     ```
3. **Wire Execution Dependencies Accurately (`bd dep`):**
   - When `blocker-id` must finish before `blocked-id` can start:
     ```bash
     bd dep <blocker-id> --blocks <blocked-id>
     # Equivalent shorthand:
     bd dep add <blocked-id> <blocker-id>
     ```
   - Verify no circular edges were introduced with `bd dep cycles`.
4. **Capture Mini-ADRs in Task Descriptions:** Record the *"why"* behind each settled decision directly in the issue description—chosen approach, key trade-offs or rejected alternatives, acceptance criteria, and (when feeding into `swarm-with-beads`) disjoint owned file paths so parallel workers can execute without conflicts.
5. **Closeout Summary:** Once shared understanding is reached and `bd` writes are complete, show the resulting work breakdown (`bd ready` / `bd dep tree <epic-id>`) and run the repo's export/sync step if configured (e.g., `bd export -o .beads/issues.jsonl`).

</supporting-info>
