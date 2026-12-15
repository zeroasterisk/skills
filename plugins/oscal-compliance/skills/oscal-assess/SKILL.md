---
name: oscal-assess
description: Assess software applications, cloud services, and IaC repositories for NIST Open Security Controls Assessment Language (OSCAL) applicability and compliance-as-code readiness. Classifies deployment archetypes (Component Definition vs. SSP vs. Assessment Results vs. Catalog/Profile), maps implemented code, Terraform/IaC, and CI tests to NIST SP 800-53 Rev 5 and NIST AI RMF controls with file:line evidence, delineates shared-responsibility boundaries, and outputs a phased OSCAL adoption plan. Use when evaluating whether and how OSCAL applies to a codebase or planning OSCAL compliance artifacts.
license: Apache-2.0
compatibility: Works with standard codebase inspection tools; no external runtime dependencies required.
metadata:
  author: ghchinoy
  version: "1.1.0"
---

# OSCAL Applicability & Readiness Assessor (`oscal-assess`)

Perform an **evidence-backed, read-only OSCAL applicability assessment** of any software repository, cloud deployment, or infrastructure-as-code (IaC) project against the [NIST OSCAL documentation](https://pages.nist.gov/OSCAL/learn/) and [canonical OSCAL content examples](https://github.com/usnistgov/oscal-content).

**Scope boundary:** This skill evaluates *whether* and *how* OSCAL models fit a target project and produces a grounded adoption plan. Do not modify target repository files during an assessment unless the user explicitly asks to execute the resulting plan. To audit or lint existing OSCAL documents, use `oscal-review`. To **author or generate** OSCAL artifacts (Catalogs from PDFs, Mapping Collections, CSV-driven Component Definitions, Assessments, or POA&Ms), defer to the upstream CNCF OSCAL Compass authoring suite: [`oscal-compass/agentic-agile-authoring`](https://github.com/oscal-compass/agentic-agile-authoring).

## Reference & Asset Files (Progressive Disclosure)

- [`references/oscal-spec-and-models.md`](references/oscal-spec-and-models.md) — Canonical NIST OSCAL links, the 3-layer / 7-model stack, deployment-archetype decision matrix, and curated index of `usnistgov/oscal-content` reference examples.
- [`references/control-mapping-guide.md`](references/control-mapping-guide.md) — Playbook for mapping application security code, IaC resources, CI tests, and GenAI/Responsible AI controls to NIST SP 800-53 Rev 5 and NIST AI RMF implementation statements, plus shared-responsibility tagging conventions.
- [`assets/assessment-report.template.md`](assets/assessment-report.template.md) — Standard output template for the OSCAL Applicability & Readiness Assessment Report.

---

## Step 1: Classify the Project Archetype & OSCAL Model Fit

Inspect the repository layout (application code, `Dockerfile`, IaC such as `terraform/` or Helm/K8s manifests, CI workflows in `.github/workflows/`, and docs) and classify the project into one or more deployment archetypes using [`references/oscal-spec-and-models.md`](references/oscal-spec-and-models.md):

| Project Archetype | Primary OSCAL Model(s) | What NOT to Author Here |
| :--- | :--- | :--- |
| **Deployable App / Reference Architecture + IaC** *(customers deploy into their own cloud accounts)* | **Component Definition** (`software` + `service`/`policy` components) + optional **Assessment Results (AR)** from CI | Do **not** author a full **SSP** — each deploying organization owns its authorization boundary, IAM users, and org policies. |
| **Operated SaaS / Hosted Platform** *(one operator runs production for tenants)* | **System Security Plan (SSP)** importing reusable **Component Definitions** + **AP / AR / POA&M** | Do not duplicate cloud provider physical/infrastructure controls — mark them as leveraged/inherited. |
| **Shared Library, Container Image, or IaC Module** | **Component Definition** (single reusable component) | Avoid full SSPs or standalone catalogs unless defining custom baselines. |
| **Compliance / Governance Policy Repo** | **Catalog** (if defining controls) or **Profile** (if tailoring baselines like FedRAMP / internal overlays) | Avoid hardcoding system-specific runtime inventory. |
| **Security Test Suite / Scanner Pipeline** | **Assessment Plan (AP)** + automated **Assessment Results (AR)** | Do not treat test output alone as an SSP without linking findings to control IDs in a Component Definition or SSP. |

**Honesty gate:** If the repository is an early prototype, throwaway demo, or internal script with no compliance consumers (no enterprise/regulated adopters, no ATO/FedRAMP/SOC 2/ISO 27001 audience), state explicitly that full OSCAL adoption is premature and recommend starting only with lightweight CI security tests.

---

## Step 2: Inventory Implemented Controls with `file:line` Evidence

Survey the codebase across six control domains using [`references/control-mapping-guide.md`](references/control-mapping-guide.md). Every claim in the assessment MUST cite verified repository files (never speculate about controls you have not inspected):

1. **Identity & Authentication (`IA-2`, `IA-5`, `IA-8`):** Verified identity middleware (IAP JWT, OIDC, mTLS, OAuth2), service-to-service auth (e.g., Cloud Tasks / Pub/Sub OIDC tokens), startup fail-fast checks preventing mock auth in production.
2. **Access Control & Least Privilege (`AC-3`, `AC-6`):** Server-side authorization/ownership checks, multi-tenancy isolation, IAM role scoping and CEL conditions in Terraform/IaC, storage bucket or proxy allowlists.
3. **Transport, Session, CSRF & Error Hygiene (`SC-8`, `SC-23`, `SI-11`, `AU-3`):** HSTS, TLS enforcement, `Host` / `X-Forwarded-Host` allowlists, CORS policies, sanitized production error bodies, request correlation IDs and structured audit logging.
4. **Data Protection & Resilience (`SC-28`, `CP-9`, `AC-3`):** Bucket public access prevention, uniform bucket-level access, KMS/encryption at rest, database point-in-time recovery (PITR), deletion protection, secrets management.
5. **Configuration, Boundary & Supply Chain (`CM-7`, `CM-8`, `SA-10`, `SI-2`):** Canonical required-API lists or service boundaries, locked dependency manifests (`uv.lock`, `go.sum`, `package-lock.json`), SHA-pinned CI actions, container vulnerability scanning, non-root container posture.
6. **AI / GenAI Governance (Optional — NIST AI RMF):** If the application invokes foundation models, inspect model registries, safety filter defaults, content provenance (SynthID, C2PA), inclusive representation taxonomies, and human-in-the-loop (HITL) approval gates.

---

## Step 3: Delineate Shared Responsibility Boundaries

Explicitly partition controls into three buckets so downstream SSP authors know exactly what they inherit vs. configure:

- **Application / IaC Implemented:** Controls directly enforced by code or IaC modules in this repo (backed by file citations).
- **Platform Inherited (Leveraged):** Controls satisfied by the underlying cloud/platform (e.g., GCP Cloud Run/GKE runtime, IAP edge proxy, KMS/storage encryption-at-rest, managed database physical security, Vertex AI service perimeter).
- **Customer / Operator Configured:** Parameters and operational controls that only the deploying organization can complete (e.g., IAP group membership, `ALLOWED_HOSTS` domains, feature flags like shared-library tenancy, organization policies, incident response, key rotation cadence).

---

## Step 4: Audit the Assessment Layer (CI & Evidence Gaps)

Inspect test directories and CI workflows (`.github/workflows/`, `Makefile`, `cloudbuild.yaml`) to determine how well existing controls are continuously verified:

1. **Test-to-CI coverage gap:** Compare security/authz unit tests on disk against the tests actually executed in CI. Flag any security tests that exist locally but are omitted from CI workflows.
2. **IaC & Supply-Chain scanning:** Check whether Terraform/K8s static compliance checks (Checkov, Trivy, OPA/Conftest), container scanning, and dependency vulnerability scanners (`govulncheck`, `pip-audit`, `npm audit`) run on PRs and emit machine-readable reports (JUnit XML, SARIF).
3. **POA&M mapping:** Identify how open security gaps (e.g., root containers, unpinned dependencies, open security issues in GitHub or `bd`) map cleanly to OSCAL **Plan of Action and Milestones (POA&M)** tracking without duplicating issue trackers.

---

## Step 5: Produce the Assessment Report & Phased Roadmap

Format the final output using [`assets/assessment-report.template.md`](assets/assessment-report.template.md), containing:

1. **Executive Summary & Model Recommendation:** Deployment archetype, recommended OSCAL model(s), target OSCAL version (default: `1.1.2` / latest `1.1.x`), and honest ROI trade-off.
2. **Control-to-Code Evidence Matrix:** Table mapping NIST SP 800-53 Rev 5 (and NIST AI RMF where applicable) control IDs → exact `file:line` citations → verification status (`Automated in CI`, `Tested locally only`, `IaC declarative`, `Manual/Policy`).
3. **Shared Responsibility Boundary Table:** Clear split across **App/IaC Implemented**, **Platform Inherited**, and **Customer Configured**.
4. **CI & Assessment Layer Gap Analysis:** Missing CI test gates, static scans, and structured evidence formats.
5. **Phased Adoption Roadmap:** Ordered phases (Phase 1: Close CI verification gaps → Phase 2: Author & schema-validate `component-definition.json` → Phase 3: Document SSP import & shared responsibility → Phase 4: Automate Assessment Results & AI RMF extensions), cross-referencing canonical templates in [`usnistgov/oscal-content`](https://github.com/usnistgov/oscal-content) and validation workflows in `oscal-review`.
