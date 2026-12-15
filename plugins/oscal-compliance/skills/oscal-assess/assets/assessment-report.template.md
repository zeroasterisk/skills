# OSCAL Applicability & Readiness Assessment: `<Project Name>`

**Target Repository:** `<path-or-url>`  
**Assessment Date:** `<YYYY-MM-DD>`  
**Target OSCAL Version:** `1.1.2`  
**Deployment Archetype:** `<Deployable App + IaC | Operated SaaS | Library/Module | Policy Repo | CI/Scanner>`  
**Recommended OSCAL Model(s):** `<e.g., Component Definition + Automated Assessment Results>`  
**Readiness Verdict:** `<HIGH_VALUE | INCREMENTAL | PREMATURE>`

---

## 1. Executive Summary

- **Why OSCAL fits (or does not fit) this project:** `<2-3 concise sentences explaining the compliance audience and ROI trade-off>`
- **Primary artifact to author:** `<e.g., compliance/oscal/component-definition.json>`
- **What stays out of scope:** `<e.g., Full SSP belongs to each deploying organization>`

---

## 2. Control-to-Code Evidence Matrix

| Control ID | Domain | Implemented Behavior | Code / IaC Evidence (`file:line`) | Verification Status |
| :--- | :--- | :--- | :--- | :--- |
| `IA-2`, `IA-8` | Identity & Auth | `<summary>` | `<path:line>` | `<CI Automated \| Local Test Only \| IaC Declarative \| Manual>` |
| `AC-3`, `AC-6` | Access Control | `<summary>` | `<path:line>` | `<status>` |
| `SC-8`, `SC-23` | Transport & CSRF | `<summary>` | `<path:line>` | `<status>` |
| `SC-28`, `CP-9` | Data & Recovery | `<summary>` | `<path:line>` | `<status>` |
| `CM-7`, `CM-8`, `SA-10` | Boundary & Supply Chain | `<summary>` | `<path:line>` | `<status>` |
| `SI-2`, `SI-11`, `AU-3` | Scanning, Errors & Audit | `<summary>` | `<path:line>` | `<status>` |

*(Add a **NIST AI RMF** table below if the repository integrates foundation models or AI agents.)*

---

## 3. Shared Responsibility Boundary

| Responsibility Tier | Scope | Examples in This Project |
| :--- | :--- | :--- |
| **App / IaC Implemented** | Enforced directly by repository code and Terraform/IaC | `<list>` |
| **Platform Inherited** | Leveraged from cloud provider / managed runtime | `<list>` |
| **Customer Configured** | Must be set by the deploying organization in their environment/SSP | `<list>` |

---

## 4. Assessment Layer & CI Gap Analysis

- **Existing security tests not wired into CI:** `<list or None>`
- **IaC / container / dependency scanning posture:** `<findings>`
- **Machine-readable evidence readiness (JUnit XML / SARIF):** `<findings>`
- **POA&M tracking alignment:** `<how open security issues map to POA&M>`

---

## 5. Phased Adoption Roadmap

1. **Phase 1 — Close CI Verification Gaps (Zero OSCAL Overhead):** `<concrete actions>`
2. **Phase 2 — Author & Schema-Validate Core OSCAL Artifact:** `<concrete actions + usnistgov/oscal-content template to mirror>`
3. **Phase 3 — Documentation & Shared Responsibility Guide:** `<concrete actions>`
4. **Phase 4 — Automated Assessment Results (AR) & Extensions (Optional):** `<concrete actions>`
