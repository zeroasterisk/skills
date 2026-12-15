# Obtaining & Using NIST OSCAL Linters and Validators

No single OSCAL validator covers every workflow: NIST's `oscal-cli` is the authoritative Metaschema validator, `compliance-trestle` excels at Python/GitOps authoring, `go-oscal` fits Go stacks, and `lula` executes live technical validations. Choose the tool that matches your repository's runtime and CI constraints.

---

## 1. `oscal-cli` (Official NIST Reference Validator)

- **Repository:** [https://github.com/usnistgov/oscal-cli](https://github.com/usnistgov/oscal-cli)
- **Best for:** Authoritative schema + Metaschema constraint validation, format conversion (XML ↔ JSON ↔ YAML), and Profile resolution.
- **Prerequisite:** Java 11+ (`java -version`).

### Install

```bash
# macOS (Homebrew)
brew install usnistgov/tap/oscal-cli

# Linux / portable zip (replace <VERSION> with latest release tag from GitHub Releases)
# Check latest release: https://github.com/usnistgov/oscal-cli/releases
curl -fsSLO "https://github.com/usnistgov/oscal-cli/releases/download/v<VERSION>/oscal-cli-<VERSION>-oscal-cli.zip"
unzip "oscal-cli-<VERSION>-oscal-cli.zip" -d "$HOME/.local/opt/oscal-cli"
ln -sf "$HOME/.local/opt/oscal-cli/bin/oscal-cli" "$HOME/.local/bin/oscal-cli"
```

### Usage

```bash
# Validate a Component Definition (supports JSON, YAML, XML)
oscal-cli component-definition validate compliance/oscal/component-definition.json

# Validate other OSCAL models (subcommand matches the model name)
oscal-cli catalog validate catalog.json
oscal-cli profile validate profile.json
oscal-cli ssp validate ssp.json
oscal-cli assessment-plan validate ap.json
oscal-cli assessment-results validate ar.json
oscal-cli poam validate poam.json

# Convert between XML, JSON, and YAML
oscal-cli component-definition convert comp.yaml --to=json -o comp.json

# Resolve a Profile into a flattened Catalog
oscal-cli profile resolve profile.json resolved-catalog.json
```

---

## 2. `compliance-trestle` & Optional `compliance-trestle-mcp` (OSCAL Compass / IBM)

- **Repositories:**
  - CLI/SDK: [https://github.com/oscal-compass/compliance-trestle](https://github.com/oscal-compass/compliance-trestle)
  - Optional MCP Server + Authoring Skills: [https://github.com/oscal-compass/agentic-agile-authoring](https://github.com/oscal-compass/agentic-agile-authoring)
- **Best for:** Python repositories, Pydantic-backed OSCAL validation, GitOps Markdown authoring, and CI validation without requiring a JVM.
- **Prerequisite:** Python 3.9+ (or `uv` / `uvx`).

### Install

```bash
# Isolated CLI install with uv (recommended)
uv tool install compliance-trestle

# Or via pip in a virtual environment
python3 -m venv .venv-oscal
.venv-oscal/bin/pip install compliance-trestle
```

### Usage (CLI)

```bash
# Validate a single OSCAL file (JSON or YAML)
trestle validate -f compliance/oscal/component-definition.json

# Validate with strict mode (checks duplicates, references, and schema)
trestle validate -f compliance/oscal/component-definition.json -m all

# Initialize a GitOps workspace and author from Markdown
trestle init
trestle import -f NIST_SP-800-53_rev5_catalog.json -o nist_800_53
```

### Optional MCP Validation (`compliance-trestle-mcp`)

If your agent harness already wires the OSCAL Compass Trestle MCP server (from `.mcp.json` in `oscal-compass/agentic-agile-authoring`), you can invoke `mcp__trestle__trestle_validate` in place of the CLI and treat pass/fail identically (keep MCP strictly optional — never make it a hard prerequisite when CLI `trestle validate` is available):

```json
{
  "mcpServers": {
    "trestle": {
      "command": "uvx",
      "args": ["--from", "compliance-trestle-mcp>=1.0.0", "trestle-mcp"]
    }
  }
}
```

---

## 3. `go-oscal` (Defense Unicorns)

- **Repository:** [https://github.com/defenseunicorns/go-oscal](https://github.com/defenseunicorns/go-oscal)
- **Best for:** Go repositories needing strongly typed OSCAL v1.0.4–v1.1.x structs or a fast zero-JVM validation binary.
- **Prerequisite:** Go 1.21+.

### Install

```bash
# Install CLI directly from Go module proxy
go install github.com/defenseunicorns/go-oscal@latest

# Or add as a Go library dependency
go get github.com/defenseunicorns/go-oscal
```

### Usage

```bash
# Validate an OSCAL JSON or YAML document
go-oscal validate --file compliance/oscal/component-definition.json
```

---

## 4. `lula` (Defense Unicorns — Assessment Execution)

- **Repository:** [https://github.com/defenseunicorns/lula](https://github.com/defenseunicorns/lula)
- **Best for:** Turning OSCAL Component Definitions into executable validations (OPA/Kyverno/API providers) that emit OSCAL **Assessment Results (AR)**.
- **Prerequisite:** Go or prebuilt release binary from GitHub Releases.

### Install

```bash
# macOS (Homebrew)
brew install defenseunicorns/tap/lula

# Or download release binary from https://github.com/defenseunicorns/lula/releases
```

### Usage

```bash
# Validate Lula-embedded OSCAL component definitions and emit Assessment Results
lula validate -f compliance/oscal/component-definition.yaml -o assessment-results.yaml

# Evaluate threshold against a previous Assessment Results baseline
lula evaluate -f assessment-results.yaml
```

---

## 5. Direct NIST JSON Schema / XML XSD Validation (Lightweight / Zero-JVM)

When you cannot install `oscal-cli` or `compliance-trestle`, download the official per-version JSON Schema directly from [`usnistgov/OSCAL` Releases](https://github.com/usnistgov/OSCAL/releases):

- **Complete schema:** `oscal_complete_schema.json`
- **Model-specific schemas:** `oscal_component_schema.json`, `oscal_ssp_schema.json`, `oscal_catalog_schema.json`, `oscal_profile_schema.json`, `oscal_assessment-plan_schema.json`, `oscal_assessment-results_schema.json`, `oscal_poam_schema.json`

Validate with Python `check-jsonschema` or Node `ajv-cli`:

```bash
# Python (uvx / pip)
uvx check-jsonschema --schemafile oscal_component_schema.json compliance/oscal/component-definition.json

# Node (ajv-cli)
npx ajv-cli validate -s oscal_component_schema.json -d compliance/oscal/component-definition.json --spec=draft7
```

---

## 6. Minimal GitHub Actions CI Validation Pattern

Pin every third-party action to a full 40-character commit SHA in production workflows:

```yaml
name: OSCAL Validation

on:
  pull_request:
    paths:
      - "compliance/oscal/**"

permissions:
  contents: read

jobs:
  validate-oscal:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<40-char-sha> # v4
      - uses: astral-sh/setup-uv@<40-char-sha>
      - name: Validate OSCAL Component Definition
        run: |
          uvx --from compliance-trestle trestle validate -f compliance/oscal/component-definition.json -m all
```
