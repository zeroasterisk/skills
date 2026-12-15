# Control-to-Code Mapping & Shared Responsibility Guide

Use this guide during `oscal-assess` to map observed source code, IaC, CI workflows, and AI governance features to NIST SP 800-53 Rev 5 and NIST AI RMF controls with verifiable evidence.

## 1. NIST SP 800-53 Rev 5 Mapping Patterns

| Control ID(s) | Family | What to Look For in Code / IaC | Typical Evidence Artifacts |
| :--- | :--- | :--- | :--- |
| `AC-3` | Access Enforcement | Server-side RBAC/ownership checks before reads/writes/deletes; storage proxy allowlists; bucket public access prevention | Authz middleware/helpers, unit tests asserting 403/PermissionError, Terraform storage ACL blocks |
| `AC-6` | Least Privilege | Dedicated non-default runtime service accounts; resource-scoped IAM bindings or CEL conditions; non-root container user | Terraform IAM modules, `Dockerfile` `USER` directive, scoped GitHub Actions `permissions:` |
| `AU-2`, `AU-3` | Audit Events & Content | Request correlation IDs (`X-Correlation-ID`), structured JSON logs capturing principal, action, timestamp, and outcome | HTTP security middleware, Cloud Logging / OpenTelemetry config, telemetry tests |
| `CM-7`, `CM-8` | Least Functionality & Inventory | Canonical enabled-API lists (e.g. `apis.txt` synced with Terraform), feature flags disabling unused routes, pinned dependency lockfiles | API allowlist + drift checks, `uv.lock` / `go.sum` / `package-lock.json`, SBOMs |
| `CP-9` | System Backup | Database point-in-time recovery (PITR), automated snapshots, delete protection | Terraform database resource blocks (`point_in_time_recovery_enablement`, `delete_protection_state`) |
| `IA-2`, `IA-5`, `IA-8` | Identification & Auth | Cryptographic JWT/OIDC verification (IAP assertions, Cloud Tasks OIDC, workload identity); rejecting plaintext spoofable headers; Secret Manager usage | Identity verifier module, startup fail-fast config checks, Secret Manager Terraform module |
| `SA-10`, `SA-11` | Developer Config Mgmt & Testing | Branch protection, SHA-pinned CI actions, automated security unit tests, SAST/IaC scanning in PR gates | `.github/workflows/*.yml`, security pytest/Go test suites, Checkov/Trivy configs |
| `SC-8`, `SC-23` | Transmission Confidentiality & Session Integrity | HSTS headers, TLS-only ingress, strict `Host` / `X-Forwarded-Host` allowlists protecting CSRF, tight CORS origins | HTTP security middleware, LB TLS config, CSRF/CORS unit tests |
| `SC-28` | Protection of Information at Rest | Cloud KMS / CMEK or cloud-managed encryption at rest, uniform bucket-level access | Terraform storage/DB definitions, KMS references |
| `SI-2`, `SI-11` | Flaw Remediation & Error Handling | Container vulnerability scanning (`containerscanning`), Renovate/Dependabot configs, generic sanitized error payloads in production (no stack traces) | `renovate.json`, `govulncheck`/`pip-audit` jobs, production error handler + tests |

---

## 2. Shared Responsibility Classification

In an OSCAL Component Definition, every `implemented-requirement` SHOULD make responsibility unambiguous using OSCAL `props` (for example, `implementation-status` or `responsibility`) or explicit statement prose:

1. **Implemented (`implemented`):** Enforced directly by code or IaC in the repository. Must cite exact file paths and tests.
2. **Partial / Shared (`partial`):** Code enforces part of the control, while the deploying organization must configure runtime parameters (e.g., setting `ALLOWED_HOSTS`, `IAP_JWT_AUDIENCE`, or IAM group membership). Pair with OSCAL `set-parameters` or `remarks` listing required operator inputs.
3. **Inherited / Leveraged (`inherited`):** Provided by the cloud provider or hosting platform (e.g., Google Cloud physical security, Cloud Run container isolation, default AES-256 encryption at rest). Reference the platform's authorization package rather than rewriting cloud-provider narratives.
4. **Customer Responsibility (`customer`):** Operational governance outside the codebase (e.g., organizational incident response, background checks, access recertification).

---

## 3. Extending OSCAL for GenAI & NIST AI RMF

Because OSCAL models are extensible via `props` (`name`, `ns`, `value`, `class`) and custom Catalogs/Profiles, generative AI applications can capture **NIST AI Risk Management Framework (AI RMF 1.0)** controls alongside NIST SP 800-53 Rev 5 without breaking OSCAL schema validation:

| AI RMF Function | Example Application Control | Suggested OSCAL Mapping Approach |
| :--- | :--- | :--- |
| **GOVERN** | Curated, version-controlled model registries (`config/*_models.py`), deprecation policies, approval gates for agentic tool execution | Custom `props` on the `software` component (e.g., `ns: "https://nist.gov/ai-rmf"`, `name: "ai-rmf-category"`, `value: "GOVERN-1.2"`) or a dedicated AI RMF `control-implementation` block |
| **MAP** | Explicit documentation of intended use, safety boundaries, and human-subject/content generation policies (`person_generation`) | `back-matter` link to Responsible AI documentation + component `props` |
| **MEASURE** | Automated evaluation suites, inclusive representation taxonomies (e.g., Monk Skin Tone Scale), content provenance verification (SynthID / C2PA) | `validation` component referencing test suites and provenance inspectors |
| **MANAGE** | Model safety filter defaults, runtime quota caps / circuit breakers, content moderation fallbacks, audit logging of prompts/outputs | `software`/`service` component `implemented-requirements` + parameter constraints |
