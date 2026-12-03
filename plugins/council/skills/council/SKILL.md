---
name: council
description: >-
  Convenes three independent, cold-start subagent delegates in parallel using named multi-model presets in ~/.config/council/roster.json (e.g., balanced, heavy, fast, or single-family overrides) with cross-family diversity guardrails, parallel distinct-model fallbacks, read-only tools, and findings-first adversarial scoring. Loops by default until all three delegates score >= 9/10, and stops as degraded instead of auto-passing if quota exhaustion collapses model diversity. Trigger on "/council", "/council <preset>", "/council <N>", "/council once", "c9", "council", "the council", "ask the council", or common misspellings ("counsil", "coucil", "concil", "councel"). Use only when the user asks for the council or a multi-model review loop. Don't use for an ordinary single-reviewer code review, a single refute pass (use adlc-prosecutor), or persona onboarding walkthroughs (use developer-friction-reviewer).
license: Apache-2.0
compatibility: Designed for Jetski / Antigravity (run_workflow, invoke_subagent, custom subagents) and T3 Code (delegate_task). Other harnesses use their native parallel subagent tool with read-only delegates and fresh context.
metadata:
  author: alanblount
  version: "1.2.0"
---

# Council

Convene three independent delegates in parallel to evaluate the user's request (code review, RFC/design critique, or architectural exploration). Every delegate runs in an **isolated subagent with zero shared context and zero shared mutable state**.

Adapted from [`t3dotgg/tstack`'s `council` skill](https://github.com/t3dotgg/tstack/blob/main/skills/council/SKILL.md) for the Jetski / Antigravity harness.

## Default Configuration

Unless the user overrides a setting in their prompt, run with these defaults:

| Setting | Default | Override Behavior |
| :--- | :--- | :--- |
| **Delegates** | `3` neutral delegates (`seats[0..2]`) | Identical prompt and zero persona framing unless the user names focus roles. |
| **Model Preset** | `default_preset` in `~/.config/council/roster.json` (`balanced`) | Pass a preset name or alias after `/council` (for example `/council heavy`, `/council fast`, or `/council 1p`). Falls back to three built-in `research` (`pro`) subagents when no `roster.json` exists. |
| **Diversity Policy** | Distinct models + cross-family floor (`policy` in `roster.json`) | Cross-family presets require `3` distinct models, `>= 2` model families, and `max_same_model: 1` (never clone one fallback across all three seats). |
| **Degraded Gate** | `allow_degraded_pass: false` | If quota or errors collapse diversity below policy, **do not** auto-pass the convergence gate. Stop, show the quota reset time, and ask whether to wait or run an explicit single-family preset. |
| **Tools & State** | Read-only | See **State & tool isolation** in section 2. |
| **Context** | Cold start every round | No inherited conversation context, no `swarm` board, no author rationale, fresh conversations every round. |
| **Scoring Rubric** | Findings-first adversarial (`10.0` minus deductions) | Delegates output `findings` (`blocker` = `-2.0`, `major` = `-1.0`, `minor` = `-0.5`) *before* `score` to stop 1-round `10/10` rubber-stamping. |
| **Convergence Gate** | All `3` score `>= 9/10`, satisfied, and `diversity.can_pass_gate == true` | Override with `/council <N>` (supports half-points such as `/council 9.5`), `c<N>`, or `/council once` for a single pass. Unscored ideation runs `1` round. |
| **Max Rounds** | `5` rounds safety cap | Stops early and reports to the user if scores plateau, diversity collapses, or remaining asks are scope creep. |

### One Slash Command, Composable Modifiers

Use the single `/council` command with optional trailing words in any order. Harnesses split `/council` at the first whitespace and pass trailing tokens verbatim, so you do not need separate slash commands per tier.

| Invocation | Preset / Behavior |
| :--- | :--- |
| **`/council`** or **`c9`** | Default `balanced` preset (strong cross-family mix), looping until all 3 score `>= 9/10`. |
| **`/council heavy`** (or `deep`, `big`, `max`, `beefy`) | Largest, highest-reasoning cross-family models for architecture, security, or high-stakes specs. |
| **`/council fast`** (or `light`, `small`, `quick`, `cheap`) | Smaller or lower-effort cross-family models for clean session histories with lower quota burn. |
| **`/council 1p`** (or other named preset in `roster.json`) | Runs any extra machine-local preset defined in `roster.json` (for example a single-provider fallback preset when external quota is exhausted). |
| **`/council <N>`** or **`c<N>`** | Sets the target score bar to `N/10` (for example `/council 8`, `/council 9.5`, `c10`). |
| **`/council once`** (or `"one round"`) | Runs one round and reports scores and findings without looping. |
| **`/council allow-degraded`** | Lets a partial or reduced-diversity round run fallbacks instead of stopping early; still labels the scorecard `DEGRADED`. |

Combine modifiers freely, for example:
* `/council heavy 9.5` — highest-reasoning preset until all 3 score `>= 9.5/10`.
* `/council fast once` — one quick sanity-check pass across lighter models.
* `/council 1p once` — one pass using the local single-family preset.

## 1. Pre-Audit Hygiene

Before convening the council on an implementation or specification:
1. Address outstanding PR/CL or document comments, fix known defects, and run local checks (build, typecheck, lint, tests, link checks).
2. Give the council the updated, verified artifact; do not defer known fixes until reviews return.
3. **Exception**: If the user wants to discard the current implementation and explore new ideas, skip fixing code that is being replaced.

## 2. Isolation Invariants (Mandatory)

Every council round must keep three strict isolation boundaries so delegates cannot anchor on you or on each other:

* **Context isolation (cold start, no rationale)**:
  * Never use shared message boards (`swarm`) or fork a delegate from your own conversation.
  * Every delegate starts in a fresh, single-round conversation and sees **only** the objective brief: the user's request, target file paths or diff snapshot, and verification status.
  * Omit defensive rationale, excuses, prior scores, and prior delegates' opinions.
* **Neutrality by default**:
  * Unless the user names focus personas, give all three delegates the **exact same neutral prompt** with zero persona roleplay. Diversity comes from distinct models (`roster.json`) and independent cold-start reads.
* **State & tool isolation**:
  * **Review / feedback (default)**: Keep delegates **read-only** (`read_file`, legacy `view_file`, or `grep_search`; no write, shell, MCP, or subagent tools) with `Workspace: "inherit"`. Default seats use the built-in read-only `research` subagent. The workflow template inspects each seat's `agent.json` or Markdown agent file and replaces any seat it cannot confirm as read-only with `research`, unless the roster sets `allow_unverified: true` (labeled `tools unverified`). In T3 Code, read-only is requested in the brief rather than enforced, so use `isolation: "worktree"`.
  * **Competing prototypes or test execution (only when required)**: Define a separate worker subagent and spawn each delegate with `Workspace: "branch"` (`workspace="branch"` in `run_workflow`) so each runs in its own isolated Git worktree.

## 3. Multi-Model Presets, Diversity Guardrails & Fallback Rules

1. **Read `~/.config/council/roster.json` first**:
   * **v2 preset schema (recommended)**: Defines `default_preset` and `presets.<name>` (`aliases`, `description`, `seats` of 3 entries, ordered `fallbacks` list, and `policy`). Each seat carries `label`, `type_name`, optional `family`, optional `model_id`, optional `quota_bucket`, and optional per-seat `fallbacks`.
   * **v1 flat schema (still supported)**: Top-level `seats` plus optional `fallbacks` (or legacy single `fallback`) and `policy`.
   * Keep machine-specific or unreleased model IDs strictly inside `~/.config/council/roster.json` and local agent configs, never in this public skill file.
2. **Model pinning**:
   * Request-time `model` values take a tier name (`inherit`, `flash_lite`, `flash`, `pro`), not a raw model ID. Documented Markdown agent frontmatter also accepts tiers only. Distinct models per seat require per-agent pinning supported by your harness; see [`references/jetski-harness.md`](references/jetski-harness.md). Custom agents are discovered at conversation start, so start a new conversation after adding new ones.
3. **Distinct parallel fallbacks (no single-model collapse)**:
   * When primary seats fail (for example `HTTP 429 RESOURCE_EXHAUSTED`), assign **distinct** replacement seats from per-seat `fallbacks` followed by preset `fallbacks`, preferring a candidate in the same `family` first.
   * Respect `policy.max_same_model` (default `1`) so a single fallback model is never cloned across all three seats.
   * When an error reports individual quota exhaustion (`Individual quota reached`), mark that seat's `quota_bucket` exhausted for the round so you do not waste calls retrying another model in the same empty bucket.
   * If two or more seats need replacement, run fallback seats **in parallel** via `parallel(...)`, never sequentially.
   * If the remaining healthy seats plus eligible fallbacks already cannot meet `policy.min_distinct_families` or `policy.min_external_seats` (and the user did not pass `allow-degraded`), skip wasted fallback spawns and return the degraded round immediately with the parsed `Resets in ...` times.
4. **Diversity policy keys (`policy`)**:
   * `min_distinct_models` (default `3` when a roster sets `policy`): minimum distinct succeeded models.
   * `min_distinct_families` (default `1` if unset; set `2` on cross-family presets): minimum distinct `family` values among succeeded seats.
   * `primary_family` + `min_external_seats`: enforces at least `N` succeeded seats whose `family != primary_family` (for example `1` minimum external seat when the primary roster starts with `2`).
   * `max_same_model` (default `1`): cap on how many seats in one round may use the same model.
   * `allow_degraded_pass` (default `false`): when `false`, a round with `diversity.met == false` sets `diversity.can_pass_gate = false` and **cannot** satisfy the convergence gate even if the surviving delegates score `10/10`.
5. **Persisting reviewer or preset updates**:
   * Verify each requested model in the live harness catalog first. Create or update its read-only custom agent under `~/.gemini/config/agents/<type_name>/`, and write the updated preset or seat to `~/.config/council/roster.json`.
6. **Default fallback when no `roster.json` exists**:
   * **Jetski / Antigravity**: Run three isolated built-in `research` subagents on `model="pro"`. State clearly in the scorecard that all three ran on one tier.
   * **T3 Code**: Use `orchestrator_capabilities` + `delegate_task` to pick three distinct models across providers at matching effort (`heavy`/`balanced`/`fast`), with `isolation: "worktree"`.
7. **Never fake or silently substitute**: Label every scorecard row with the template's `delegate` string (`type_name`, tier/pin, fallback note, and intended label). Name a model only when the harness reported or pinned it.

## 4. Running a Council Round in Jetski

See [`references/jetski-harness.md`](references/jetski-harness.md) for the v2 `roster.json` schema and `run_workflow` template.

1. **Resolve the preset from the user's prompt**:
   * Map modifier words (`heavy`/`deep`/`big`/`max`, `fast`/`light`/`small`/`quick`, `1p`, etc.) to `args["preset"]`. Omit `preset` to use `roster.json`'s `default_preset`.
   * If the user asks for an unknown preset, list the available presets from `roster.json` and stop rather than silently switching tiers.
2. **Prepare an objective, pointer-based brief**:
   * Write the diff, draft, or problem statement to `<appDataDir>/brain/<conversation-id>/scratch/council-round-<N>-context.md`, **never** inside the repository working tree.
   * Include the user's goal, target file paths or snapshot, and exact verification checks already run.
   * Instruct each delegate to follow the **findings-first adversarial rubric**: list concrete findings (`blocker` = `-2.0`, `major` = `-1.0`, `minor` = `-0.5`) *first*, then compute `score` out of 10 (`N/10`, starting from `10.0` minus deductions) and `satisfied` (`true/false`).
   * Require an `encode` field per finding: the lint rule, type, or test that catches this class of defect mechanically, or `none` if it needs judgment.
   * Do **not** tell delegates the target score bar (such as `9/10` or `9.5/10`), or they may inflate scores to end the loop.
3. **Fan out 3 isolated delegates in parallel**:
   * **Preferred (`run_workflow` enabled)**: Run a single `run_workflow` call with `Args={"context_path": "...", "is_scored_review": true, "round": 1, "preset": "<optional>", "allow_degraded": false}`. Keep `findings` *before* `score` in the `finish` JSON Schema `properties` and `required` list.
   * **Fallback (`invoke_subagent`)**: Emit three `invoke_subagent` calls in the **same turn** (`TypeName` set to each preset seat's `type_name`, omitting `Model` so each pinned agent keeps its model), then end your turn and wait reactively. Apply the same diversity and no-duplicate-fallback rules if any call errors.

## 5. Synthesis, Target Score Loops & Scope Defense

1. **Check `diversity` before grading convergence**:
   * If `diversity.degraded` is `true` and `diversity.can_pass_gate` is `false`: **stop looping immediately**. Report any findings returned by the seats that did succeed, list exact `quota_resets` or errors, explain which diversity requirement failed, and tell the user they can wait for quota reset or re-run with an explicit single-family preset (for example `/council 1p`). Never mark a degraded round as passed.
2. **Synthesize honestly**: Summarize:
   * **High-value findings** backed by concrete file/line or architectural evidence.
   * **Disagreements** across delegates (surface split opinions explicitly; never average them away).
   * **Recommended next steps**.
   * **Checks to add**: findings with a non-`none` `encode` field or repeated across rounds. Add the mechanical check alongside the fix.
3. **Treat 1-round `10/10` as a sycophancy smell & fight scope creep**:
   * Enforce findings-first deductions (`blocker` `-2.0`, `major` `-1.0`, `minor` `-0.5`).
   * Reject out-of-scope features, speculative abstractions, and stylistic churn. Fix every real in-scope defect while keeping scope tight.
4. **Multi-round convergence & target score gates**:
   * Each full 3-delegate pass counts as **one round**.
   * **Stopping rule**:
     * **Default (`/council` or `c9`)**: `diversity.can_pass_gate == true`, every delegate scores **`>= 9/10`**, `satisfied: true`, and no valid in-scope blockers remain.
     * **Custom score bar (`/council <N>`, `c<N>`)**: Same gate with `float(score.split("/")[0]) >= N` (`no score` never passes).
     * **Single-pass override (`/council once` or exploratory prompts)**: Stop after Round 1 and present findings.
   * When valid in-scope fixes remain, implement the fixes, re-run checks, write a fresh clean snapshot (without prior scores or excuses), and launch **three brand-new cold-start delegates** (capped at `5` rounds max unless requested).
   * If a delegate withholds points solely for scope creep or scores plateau at the round cap, stop, decline the scope creep explicitly, and report honest scores.

## 6. Scorecard Output Placement

For scored reviews, show the preset, status, and every round in this Markdown table:

```markdown
## Council review

Preset: `balanced` · Rounds: 2 · Diversity: OK (3 models, 2 families)

| Delegate | Round 1 | Round 2 |
| --- | --- | --- |
| council-seat-1 (pinned; intended: <Model 1>) | 7.5/10 | 9.5/10 |
| council-seat-2 (pinned; intended: <Model 2>) | 8/10 | 9.5/10 |
| council-seat-3 (pinned; intended: <Model 3>) | 7/10 | 9/10 |
```

When a round is degraded, replace `Diversity: OK (...)` with `Diversity: DEGRADED (<reason>; gate not passed)` and include any quota reset window.

* **Honest labels & scores**: Use each delegate's `delegate` string from the template output (including any fallback substitution). Write `no score` when a delegate errors or omits a score; never invent one.
* **Chat-only by default**: Show the `## Council review` scorecard in chat only. Do **not** paste `## Council review` scorecards or internal agent process artifacts into PR/CL descriptions or published documents unless the user or target repo's `AGENTS.md` explicitly asks for them.
