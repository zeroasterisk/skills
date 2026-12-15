# OSCAL Document Review Checklist (`P0` / `P1` / `P2`)

Use this rubric alongside [`scripts/lint_oscal.py`](../scripts/lint_oscal.py) and authoritative external validators (`oscal-cli`, `compliance-trestle`, `go-oscal`) when reviewing any OSCAL document.

---

## P0 — Conformance & Integrity Blockers (Must Fix Before Merge/Publish)

| ID | Check | What Fails | Fix |
| :--- | :--- | :--- | :--- |
| **P0-1** | **Schema & Metaschema Conformance** | External validator (`oscal-cli` / `trestle` / `go-oscal` / NIST JSON Schema) reports syntax, type, required-field, or Metaschema constraint errors. | Resolve every schema error against the target `oscal-version` schema from `usnistgov/OSCAL`. |
| **P0-2** | **Valid Model Wrapper & Version** | Top-level JSON/YAML object has multiple keys, an unrecognized root key, or missing/invalid `metadata.oscal-version`. | Wrap in one canonical OSCAL root key (`catalog`, `profile`, `mapping-collection`, `component-definition`, `system-security-plan`, `assessment-plan`, `assessment-results`, `plan-of-action-and-milestones`) and set `oscal-version` (e.g., `"1.1.2"`). |
| **P0-3** | **UUID Validity & Uniqueness** | Missing top-level `uuid`, non-RFC 4122 UUID strings (e.g., `"1234"`, `"TODO"`), or duplicate UUIDs reused across multiple elements. | Generate distinct RFC 4122 v4 UUIDs (`uuidgen` / Python `uuid.uuid4()`) for every document, component, control-implementation, implemented-requirement, party, and back-matter resource. |
| **P0-4** | **Required `metadata` Fields** | Missing `title`, `last-modified`, `version`, or `oscal-version`; or `last-modified` missing timezone offset (`Z` or `±HH:MM`). | Populate all four required `metadata` fields; format `last-modified` as RFC 3339 date-time with explicit timezone. |
| **P0-5** | **Internal Reference Integrity** | Dangling `component-uuid`, `party-uuids`, `role-id`, or `#<uuid>` back-matter references pointing to missing or undeclared IDs. | Ensure every referenced UUID/role-id is declared in the same document (or valid imported document). |
| **P0-6** | **Model-to-Scope Mismatch** | Publishing a fabricated SSP for a deployable OSS/reference application (inventing customer boundaries/personnel) instead of a Component Definition. | Refactor into a `component-definition` so deploying organizations import it into their own SSP. |

---

## P1 — Accuracy, Drift & Responsibility Hazards (Fix Before Release)

| ID | Check | What Fails | Fix |
| :--- | :--- | :--- | :--- |
| **P1-1** | **Control-to-Code Drift** | Implementation statements cite nonexistent files, renamed env vars, deprecated APIs, or security checks that were removed or refactored. | Run `lint_oscal.py --repo-root <repo>` and inspect cited `file:line` paths directly to verify behavior matches prose. |
| **P1-2** | **Hidden Shared Responsibility** | A control is described as fully satisfied by the app even though it depends on operator config (`ALLOWED_HOSTS`, IAM group bindings, KMS rotation) or cloud-provider inheritance. | Explicitly separate **App/IaC Implemented**, **Platform Inherited**, and **Customer Configured** responsibilities in `props`, `set-parameters`, or `remarks`. |
| **P1-3** | **Vague / Boilerplate Control Prose** | Statements like `"Handled by platform"`, `"Compliant"`, or `"TBD"` that give an assessor zero verifiable mechanism. | Name the exact module, Terraform resource, HTTP header, IAM condition, or test file enforcing the control. |
| **P1-4** | **Unverified CI Evidence Claims** | Document claims continuous automated testing for a control whose unit test or scanner is not actually wired into CI workflows. | Either wire the test into CI or downgrade the claim to manual/local verification until CI runs it. |
| **P1-5** | **Broken `source` / `import-profile` Hrefs** | `control-implementations[].source` or `import-profile.href` points to a local path that breaks outside the author's laptop or an unversioned URL. | Reference a canonical `usnistgov/oscal-content` pinned URL (commit/tag) or a `#<resource-uuid>` entry in `back-matter.resources`. |
| **P1-6** | **Incorrect SP 800-53 Control IDs** | Malformed IDs (e.g., `AC-03` or `AC 3` instead of lowercase `ac-3`, or `ac-2(1)` instead of OSCAL's `ac-2.1` enhancement notation). | Use OSCAL SP 800-53 Rev 5 canonical lowercase IDs (`ac-3`, `ia-2.1`, `sc-8.1`) matching `NIST_SP-800-53_rev5_catalog.json`. |
| **P1-7** | **Broken Control → Rule → Check Traceability** | Paired `service`/`software` and `validation` components define rules or automated checks that cannot be traced end-to-end (`Control ID → Service Component Rule → Validation Component Check → Compliance Status`). | Align rule IDs across `service`/`software` component `props` and `validation` component checks (following the OSCAL Compass `agentic-agile-authoring` rule-check mapping pattern) so assessments evaluate verifiable checks. |

---

## P2 — Interoperability & Maintainability Improvements

| ID | Check | Recommendation |
| :--- | :--- | :--- |
| **P2-1** | **Parameter Bindings (`set-parameters`)** | Bind organization/default parameters for parameterized controls (e.g., HSTS `max-age`, signed URL TTL, log retention) rather than burying values only in prose. |
| **P2-2** | **Namespaced Custom `props`** | Always attach an explicit `ns` URI (e.g., `https://nist.gov/ai-rmf` or an organization URI) on custom `props` to avoid colliding with NIST-reserved property names. |
| **P2-3** | **`back-matter` Integrity** | Include `media-type` and cryptographic `hashes` (`SHA-256`) on `back-matter.resources[].rlinks[]` pointing to external evidence or diagrams. |
| **P2-4** | **Pattern Alignment with `usnistgov/oscal-content`** | Cross-check component structure, `statements[]` granularity (`ac-3_smt`), and `responsible-roles` layout against `examples/component-definition/` or `examples/ssp/` in [`usnistgov/oscal-content`](https://github.com/usnistgov/oscal-content). |
| **P2-5** | **Version Currency** | Target OSCAL `1.1.2` (or latest `1.1.x`) unless constrained by a downstream GRC platform requiring `1.0.4`. |
