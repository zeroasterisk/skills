# NIST OSCAL Specification, Models & `oscal-content` Reference

## Canonical NIST Documentation & Specification Links

- **OSCAL Learning Portal:** [https://pages.nist.gov/OSCAL/learn/](https://pages.nist.gov/OSCAL/learn/)
- **OSCAL Home & Documentation:** [https://pages.nist.gov/OSCAL/](https://pages.nist.gov/OSCAL/)
- **Walkthrough Tutorials:** [https://pages.nist.gov/OSCAL/learn/tutorials/](https://pages.nist.gov/OSCAL/learn/tutorials/)
- **Model Reference Documentation:** [https://pages.nist.gov/OSCAL/reference/latest/](https://pages.nist.gov/OSCAL/reference/latest/)
- **Normative Specification & Schemas (`usnistgov/OSCAL`):** [https://github.com/usnistgov/OSCAL](https://github.com/usnistgov/OSCAL) (releases publish JSON Schema, XML XSD, and converters per OSCAL version, e.g., `v1.1.2` / `v1.1.3`)
- **Official Catalogs, Baselines & Examples (`usnistgov/oscal-content`):** [https://github.com/usnistgov/oscal-content](https://github.com/usnistgov/oscal-content)
- **NIST Metaschema Framework:** [https://pages.nist.gov/metaschema/](https://pages.nist.gov/metaschema/)

---

## The Three-Layer Architecture (Seven Core Models)

Every OSCAL document is serialized in **JSON**, **YAML**, or **XML** and shares three cross-cutting structural primitives: a root RFC 4122 **UUID**, a required **`metadata`** block (`title`, `last-modified`, `version`, `oscal-version`, plus optional `roles`, `parties`, `revisions`), and an optional **`back-matter`** section for attached evidence, diagrams, and external citations.

| Layer | Model | JSON Root Key | Core Purpose |
| :--- | :--- | :--- | :--- |
| **1. Control Layer** | **Catalog** | `catalog` | Authoritative hierarchical library of controls, enhancements, parameters, and guidance (e.g., NIST SP 800-53 Rev 5, NIST CSF). |
| **1. Control Layer** | **Profile** | `profile` | Selects, filters, tailors, and combines controls from one or more catalogs into a compliance baseline (e.g., SP 800-53 Moderate, FedRAMP Moderate). |
| **2. Implementation Layer** | **Component Definition** | `component-definition` | Reusable description of how discrete software, hardware, service, policy, or validation components satisfy controls—enabling inheritance and multi-system reuse. |
| **2. Implementation Layer** | **System Security Plan (SSP)** | `system-security-plan` | Complete security implementation for a specific deployed system boundary, importing a Profile and assembling Component Definitions plus leveraged authorizations. |
| **3. Assessment Layer** | **Assessment Plan (AP)** | `assessment-plan` | Scope, schedule, tasks, and methods assessors use to evaluate an SSP. |
| **3. Assessment Layer** | **Assessment Results (AR)** | `assessment-results` | Observations, automated/manual test evidence, risks, and findings gathered during assessment execution. |
| **3. Assessment Layer** | **Plan of Action & Milestones (POA&M)** | `plan-of-action-and-milestones` | Tracks open deficiencies, risk dispositions, remediation milestones, and target completion dates. |

---

## Curated `usnistgov/oscal-content` Examples Index

Use the official NIST content repository ([`https://github.com/usnistgov/oscal-content`](https://github.com/usnistgov/oscal-content)) as the canonical structural reference when authoring or reviewing OSCAL files:

### Control Layer Catalogs & Profiles (NIST SP 800-53 Rev 5)
- **Full SP 800-53 Rev 5 Catalog (JSON):**
  `https://github.com/usnistgov/oscal-content/tree/main/nist.gov/SP800-53/rev5/json/NIST_SP-800-53_rev5_catalog.json`
- **SP 800-53 Rev 5 Baselines (Low, Moderate, High, Privacy):**
  `https://github.com/usnistgov/oscal-content/tree/main/nist.gov/SP800-53/rev5/json/`
  - `NIST_SP-800-53_rev5_LOW-baseline_profile.json`
  - `NIST_SP-800-53_rev5_MODERATE-baseline_profile.json`
  - `NIST_SP-800-53_rev5_HIGH-baseline_profile.json`
  - `NIST_SP-800-53_rev5_PRIVACY-baseline_profile.json`
- **Resolved Baseline Catalogs** *(pre-resolved profiles useful for fast control lookups)*:
  `NIST_SP-800-53_rev5_MODERATE-baseline-resolved-profile_catalog.json`

### Implementation Layer Examples
- **Component Definition Examples (`examples/component-definition/`):**
  `https://github.com/usnistgov/oscal-content/tree/main/examples/component-definition`
  - Demonstrates `components[]` (`type`: `software`, `service`, `policy`, `validation`, etc.), `control-implementations[]` referencing an SP 800-53 catalog/profile `source`, and `implemented-requirements[]` with `statements[]` and `set-parameters[]`.
- **System Security Plan Examples (`examples/ssp/`):**
  `https://github.com/usnistgov/oscal-content/tree/main/examples/ssp`
  - Standard enterprise SSP (`ssp-example.json` / `.xml`) and leveraged SaaS inheritance pattern (`oscal_leveraging-example_ssp.xml`), showing `system-characteristics`, `system-implementation`, `leveraged-authorizations`, and `control-implementation`.

### Assessment Layer Examples
- **Assessment Plan (`examples/ap/`):**
  `https://github.com/usnistgov/oscal-content/tree/main/examples/ap`
- **Assessment Results (`examples/ar/`):**
  `https://github.com/usnistgov/oscal-content/tree/main/examples/ar`
- **POA&M (`examples/poam/`):**
  `https://github.com/usnistgov/oscal-content/tree/main/examples/poam`

---

## Component Definition `type` Values

When decomposing a repository into OSCAL `components[]`, choose standard OSCAL component types:

| Component `type` | Typical Repository Artifact |
| :--- | :--- |
| `software` | Application server, API backend, web UI, CLI binary, container image |
| `service` | Deployed cloud service configuration, Terraform infrastructure module, managed queue/DB wiring |
| `policy` | Security policy document, IAM role policy definition, org-policy baseline |
| `process` / `procedure` | CI/CD release pipeline, incident response runbook, key rotation workflow |
| `validation` | Security unit test suite, Checkov/Trivy/OPA policy bundle, vulnerability scanner |
| `interconnection` | External API integration, VPC peering, load balancer / IAP ingress boundary |
