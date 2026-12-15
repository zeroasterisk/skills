---
name: okf-migrate
description: Assess Open Knowledge Format (OKF) v0.1/v0.2 bundles, tooling codebases (validators, converters, graph engines, MCP servers), protobuf/API schemas, and agent skills for OKF v0.3 migration readiness. Produces a read-only, severity-tiered Migration Assessment Report with file:line evidence, breaking-change impact (bare path fields, current-only verification downgrades), a Hard Decisions Register, and a phased migration plan. Use when auditing an OKF bundle, codebase, proto, or skill before porting from v0.2 to v0.3.
license: Apache-2.0
compatibility: Requires python3 for automated bundle scanning; codebase assessment works with standard file inspection tools.
metadata:
  author: ghchinoy
  version: "1.2.1"
---

# OKF v0.3 Migration Assessment (`okf-migrate`)

Perform a **read-only, evidence-based migration assessment** of any OKF v0.1/v0.2 artifact targeting **OKF v0.3** ([canonical spec](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md)).

**Scope boundary:** This skill only assesses readiness and plans migrations. Do not modify target bundles, codebases, or schemas during an assessment unless the user explicitly asks to execute the resulting plan. To author or edit OKF bundles directly, use `okf-author` or upstream `okf-generate`.

## Reference & Script Files (Progressive Disclosure)

- [`references/v0.2-to-v0.3-checklist.md`](references/v0.2-to-v0.3-checklist.md) — Normative delta matrix between OKF v0.2 and v0.3 covering breaking changes, additive features, consumer resilience rules (§11.2), Mode B blind-spot checks, and deferred items (§12.2).
- [`scripts/assess_bundle.py`](scripts/assess_bundle.py) — Zero-dependency (stdlib Python 3 + optional PyYAML with duplicate-key detection) read-only scanner for OKF bundle directories. Supports `--format markdown|json`, `--strict` (alias for `--fail-on p0`), and `--fail-on p1` for post-wave reassessment gates.
- [`scripts/test_assess_bundle.py`](scripts/test_assess_bundle.py) — Stdlib `unittest` suite for `assess_bundle.py`.

## Step 1: Classify the Target & Discover All Workspaces

Inspect the target repository or directory and classify it into one or more modes (a repo can be **hybrid**, such as a Go CLI with companion TypeScript packages, `testdata/` bundles, and an Agent Plugin):

| Target Kind | Examples | Assessment Mode |
| :--- | :--- | :--- |
| **OKF Bundle** | Knowledge repos, `testdata/` fixtures, taxonomy bundles | Mode A (Bundle Assessment) |
| **OKF Tooling / App** | `binder`, `knot`, validators, converters, MCP servers, viewers | Mode B (Codebase Assessment) |
| **Schema / Proto / API** | `okf-proto`, JSON schemas, GraphQL/Connect contracts | Mode B + Schema Delta |
| **Agent Skills / Docs** | `okf-author`, `okf-validate`, `okf-convert`, prompt templates | Mode B + Skill/Doc Audit |

**Polyglot & companion workspace check (required for Mode B):** Before auditing source files, enumerate **all** language manifests (`go.mod`, `package.json`, `pyproject.toml`, `Cargo.toml`) and any cross-language conformance harnesses (e.g., `<repo>/scripts/conformance/`). Companion packages (such as a TypeScript frontend package bound to Go trust rules in CI) MUST be audited alongside the primary codebase.

**Multi-repo dependency ordering:** When assessing multiple repositories together, parse cross-repo imports in `go.mod` / `package.json` first so leaf libraries (e.g. `okf-proto`) are ordered ahead of consumers (`binder` → `knot` + bundles) rather than placed in parallel waves.

---

## Mode A: Bundle Assessment (v0.1/v0.2 → v0.3)

Run the read-only bundle scanner against each bundle root:

```bash
python3 scripts/assess_bundle.py /path/to/bundle --format markdown
```

(Pass `--format json` for structured output, `--strict` / `--fail-on p0` to gate on breaking findings, or `--fail-on p1` for post-wave verification expecting `0 P0, 0 P1`.)

Verify and categorize every finding against [`references/v0.2-to-v0.3-checklist.md`](references/v0.2-to-v0.3-checklist.md):

1. **P0 — Breaking changes (§13.1):**
   - **Bare path fields (§6.2):** `resource`, `sources[].resource`, `computation`, `executor.resource`, `attester.resource`, `superseded_by` without a leading `/` that resolve from the bundle root rather than the file's directory.
   - **Trust-tier downgrades (§5.3):** Concepts where every valid `verified[].at < generated.at` (upstream finding `I204`) or where `team:` was used in `verified` expecting `human-reviewed` (§7).
2. **P1 — Conformance & parsing hazards:**
   - Duplicate YAML keys or YAML parse errors (§4).
   - Frontmatter present on `log.md` (§9) or non-root `index.md` (§8), or non-ISO `YYYY-MM-DD` date headings in `log.md` (§9).
   - Incomplete or non-mapping `verified[]` entries missing `by` or `at` (§5.2, §11.2), or malformed actor strings lacking both `<producer>/<version>` and `<scheme>:<id>` (§7; custom schemes like `service:foo` are valid).
   - Scalar `tags` containing commas (`tags: a, b`), because v0.3 consumers MUST NOT split scalar `tags` on commas (§11.2).
   - Date-time timestamps missing a UTC offset (§5) or unparseable `stale_after` (§5.5).
   - `Attested Computation` defects: missing `runtime`, map-shaped `parameters` instead of `{ name, type }` list, scalar/non-mapping `executor` or `attester` (or missing `resource`), missing `# Computation` heading, or indented instead of fenced code blocks (§10.2, §10.3).
   - `superseded_by` on non-deprecated concepts or holding non-path values such as bare IDs (catches core-key collisions with custom concept types, §5.4).
   - Legacy v0.1 constructs (`timestamp`, `# Citations`).
3. **P2 — Additive opportunities & hygiene:**
   - Root `index.md` missing `okf_version: "0.3"`, `title`, `description`, or `license` (§8.1).
   - `status: deprecated` concepts that could adopt `superseded_by` (§5.4).
   - Non-concept `.md` files (`README.md`, `AGENTS.md`, `SKILL.md`) that stay conformant under §3.2 but trigger validator warnings.
   - Unprefixed producer-defined frontmatter keys that lack the `x-<producer>-<name>` collision guarantee (§4.1).
   - Subdirectory-bundle body links: prefer **file-relative links in Markdown bodies** (`foo.md`, `../tables/orders.md`) and **leading `/` in frontmatter path fields** (`/references/attesters/check.py`) per `okf-generate` Step 4.2–4.3 so body links do not 404 on GitHub's web UI when the bundle lives in a repo subdirectory (e.g. `okf/`).

---

## Mode B: Codebase, Schema & Skill Assessment

Audit every discovered language workspace against the **12-point v0.3 readiness matrix** in [`references/v0.2-to-v0.3-checklist.md`](references/v0.2-to-v0.3-checklist.md), collecting `file:line` evidence for each item:

1. **Path resolution & sandboxing (§6, §12.1):** Unified link + path-field resolver, bundle-root symlink escape guard, and optional §12.1 fallback gated to `okf_version <= 0.2` / unversioned bundles.
2. **Current-only trust tiers, SQL views & actors (§5.3, §7):** Filter `verified` to `at >= generated.at` (when `generated` is present), preserve older events as history, map `team:` to `machine-confirmed`, widen actor validators (`IsValidActor` / `isValidActor`) to accept arbitrary `<scheme>:<id>` values as non-human, and audit **downstream SQL views / materialized projections** (e.g., `derivation.sql`, DDL) that recompute trust tiers from attestation tables.
3. **Concept discovery & assets (§3.2, §11.1):** Skip `.md` files without frontmatter/`type` (warn, do not fail conformance), ignore dot-paths, classify non-`.md` as assets.
4. **YAML 1.2 & nested round-trip preservation (§4, §4.1):** Core schema, duplicate-key handling (producers MUST NOT emit duplicate keys; consumers MAY reject and validators SHOULD flag duplicates), quoting number/boolean/colon scalars on emit, and MUST-preserve unknown keys **at every nesting level** (audit nested sub-schemas such as Zod `Actorstamp`/`Source` `.passthrough()`, JSON Schema `additionalProperties`, and Protobuf structs, not just top-level concepts).
5. **Timestamps (§5):** All 6 timestamp keys (`generated.at`, `verified[].at`, `stale_after`, `sources[].last_modified`, `usage_window.from`, `usage_window.to`) accepting RFC 3339 `date-time` and `full-date` (UTC midnight), quoted or native; reject offset-less datetimes.
6. **Fail-closed lifecycle (§5.4, §5.5):** Unparseable `stale_after` never fresh; unknown `status` not `stable` and excluded from current-knowledge filters.
7. **Consumer resilience (§11.2):** `null`/`""`/`[]` = absent; single item accepted as 1-element list for `tags`/`sources`/`verified`/`parameters` without comma-splitting `tags`; ignore incomplete family entries with warning.
8. **Index & log rules (§8.1, §9):** Preserve root `index.md` frontmatter (`okf_version`, `title`, `description`, `license`, `x-*`) on regeneration; flag/strip frontmatter in `log.md` and subdirectory `index.md`; check `YYYY-MM-DD` date headings in `log.md`.
9. **Bundle graph edges (§6.4):** Include concept-resolving path fields as directed edges alongside Markdown links.
10. **Deprecation & `superseded_by` (§5.4):** Parse/follow `superseded_by` and reconcile with any domain-specific replacement edges (e.g., `replacedBy`).
11. **Attested Computation (§10):** Require `runtime` + `attester` before showing attested; `parameters` require `name` + `type` (`required` defaults `false`); deterministic fenced `# Computation` locator; verdict minimum `{ ok, reason? }`.
12. **Extensions, schemas, CLI/UI copy, local tool versions, skills & spec-watch hygiene (§4.1, §12.2):** Audit unprefixed custom keys (`relations`, `scheme`, `superseded_by` on custom types, etc.) for `x-` collision risk; check protobuf/API structs for new fields (`superseded_by`, bundle metadata, historical vs. current `verified`); probe installed/pinned CLI versions (`binder --version`, `okf-proto --version`, `Makefile` CI gates); sweep user-facing CLI help text (`cmd/`), web UI components (`web/`), nested `**/README.md` badges, and bundled skills/docs for stale `"OKF v0.2"` / `"0.2"` copy; recommend a lightweight upstream spec-watch manifest (e.g., `<repo>/scripts/upstream-okf.json` pinning `SPEC.md` hash + upstream validator release) as a standard `P2` hygiene item.

Also check **producer write paths** (e.g., `enrich`, `convert`, `ingest`, `apply`): verify whether mechanical edits accidentally bump `generated.at` and invalidate existing human verifications.

---

## Step 2: Produce the Migration Assessment Report

Always present findings in this four-part structure:

1. **Executive Summary:** Target kind, discovered workspaces, current OKF version, overall readiness (`READY` | `NEEDS_DECISIONS` | `BREAKING_WORK`), and finding counts (`P0` / `P1` / `P2`).
2. **Findings Table:** Severity, Spec Section, Location (`file:line`), Current Behavior, Required v0.3 Behavior.
3. **Hard Decisions Register:** Policy and architecture choices that cannot be automated (e.g., re-verify vs. downgrade stale `verified` docs; `x-` key rename vs. dual-read; §12.1 fallback longevity; `superseded_by` vs. 1-to-many domain replacement edges; path-field edge origin tagging).
4. **Phased Migration Plan:** Ordered, dependency-respecting phases (tracing cross-repo `go.mod`/`package.json` imports first).

## Step 3: Post-Wave Reassessment Verification Loop

After each migration wave ships, re-run `okf-migrate` against the migrated target:
- Run `assess_bundle.py <bundle> --fail-on p1` on every **production bundle and v0.3 fixture** to confirm **0 P0, 0 P1**.
- Distinguish **deliberate legacy-compat test fixtures** (e.g., `testdata/` bundles that intentionally exercise §12.1 v0.2 bare-path fallbacks or v0.1 `# Citations` migration): exempt them from the `0 P0, 0 P1` gate and note the exemption explicitly in the reassessment table.
- Re-verify every `P0` and `P1` row from the initial Mode B Findings Table (including companion packages and SQL views) and record the before/after delta.
