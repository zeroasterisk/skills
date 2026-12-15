#!/usr/bin/env bash
# go2lean Formal Verification Pre-Flight Checker
#
# Zero-dependency read-only diagnostic verifying that a Go module and local
# environment are ready for Lean 4 formal verification via go2lean.
#
# Checks:
#   1. Target directory & go.mod presence (plus declared Go version)
#   2. Go toolchain installed (`go version`, recommends Go >= 1.24 for `go tool`)
#   3. go2lean availability (`go tool go2lean` in go.mod or `go2lean` on PATH)
#   4. Lean 4 / Lake toolchain (`lake`, `lean`, `elan`) & `./lean` Lake project
#   5. Optional `uvx` availability for `lean-lsp-mcp`
#   6. Dependency & modeling audit (`go2lean needs <pkg>`)
#
# Usage:
#   ./scripts/preflight_go2lean.sh [OPTIONS] [target_dir]
#
# Options:
#   --pkg <pattern>   Go package pattern for `go2lean needs` (default: ./...)
#   --json            Emit machine-readable JSON report to stdout
#   -h, --help        Show this help message and exit
#
# Exit Codes:
#   0  All required checks passed (warnings permitted)
#   1  One or more required checks failed
#   2  Invalid CLI usage or target directory not found

set -euo pipefail

JSON_MODE=0
PKG_PATTERN="./..."
TARGET_DIR=""

usage() {
  sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --json)
      JSON_MODE=1
      shift
      ;;
    --pkg)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "Error: --pkg requires a non-empty Go package pattern" >&2
        exit 2
      fi
      PKG_PATTERN="$2"
      shift 2
      ;;
    --pkg=*)
      PKG_PATTERN="${1#--pkg=}"
      if [ -z "$PKG_PATTERN" ]; then
        echo "Error: --pkg requires a non-empty Go package pattern" >&2
        exit 2
      fi
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ -n "$TARGET_DIR" ]; then
        echo "Error: unexpected extra positional argument: $1" >&2
        exit 2
      fi
      TARGET_DIR="$1"
      shift
      ;;
  esac
done

TARGET_DIR="${TARGET_DIR:-.}"
if [ ! -d "$TARGET_DIR" ]; then
  echo "Error: target directory not found: $TARGET_DIR" >&2
  exit 2
fi

TARGET_ABS="$(cd "$TARGET_DIR" && pwd)"

PASS_COUNT=0
WARN_COUNT=0
FAIL_COUNT=0

CHECK_IDS=()
CHECK_STATUSES=()
CHECK_SUMMARIES=()
CHECK_DETAILS=()
CHECK_FIXES=()

json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\t'/\\t}"
  s="${s//$'\r'/\\r}"
  s="${s//$'\n'/\\n}"
  printf '%s' "$s"
}

add_check() {
  local id="$1"
  local status="$2"
  local summary="$3"
  local detail="${4:-}"
  local fix="${5:-}"

  CHECK_IDS+=("$id")
  CHECK_STATUSES+=("$status")
  CHECK_SUMMARIES+=("$summary")
  CHECK_DETAILS+=("$detail")
  CHECK_FIXES+=("$fix")

  case "$status" in
    PASS) PASS_COUNT=$((PASS_COUNT + 1)) ;;
    WARN) WARN_COUNT=$((WARN_COUNT + 1)) ;;
    FAIL) FAIL_COUNT=$((FAIL_COUNT + 1)) ;;
  esac
}

# 1. Go module check
HAS_GOMOD=0
GOMOD_PATH="$TARGET_ABS/go.mod"
GOMOD_GO_VER=""
if [ -f "$GOMOD_PATH" ]; then
  HAS_GOMOD=1
  GOMOD_GO_VER="$(awk '/^go[[:space:]]+/ { print $2; exit }' "$GOMOD_PATH" || true)"
  add_check \
    "go_module" \
    "PASS" \
    "Found go.mod (go ${GOMOD_GO_VER:-unspecified})" \
    "$GOMOD_PATH"
else
  add_check \
    "go_module" \
    "FAIL" \
    "No go.mod found in $TARGET_ABS" \
    "" \
    "Run preflight from a Go module root or pass the Go module path."
fi

# 2. Go toolchain check
GO_BIN=""
GO_VER_STR=""
if GO_BIN="$(command -v go 2>/dev/null || true)" && [ -n "$GO_BIN" ]; then
  GO_VER_STR="$("$GO_BIN" version 2>/dev/null || true)"
  go_minor="$(printf '%s' "$GO_VER_STR" | sed -nE 's/.*go([0-9]+)\.([0-9]+).*/\1.\2/p')"
  go_maj="${go_minor%%.*}"
  go_min="${go_minor#*.}"
  if [ -n "$go_maj" ] && [ -n "$go_min" ] && { [ "$go_maj" -gt 1 ] || { [ "$go_maj" -eq 1 ] && [ "$go_min" -ge 24 ]; }; }; then
    add_check \
      "go_toolchain" \
      "PASS" \
      "Go toolchain available ($GO_VER_STR)" \
      "$GO_BIN"
  else
    add_check \
      "go_toolchain" \
      "WARN" \
      "Go toolchain is older than 1.24 ($GO_VER_STR); 'go tool' directive requires Go >= 1.24" \
      "$GO_BIN" \
      "Upgrade Go to >= 1.24 for 'go tool go2lean', or install a standalone go2lean binary on PATH."
  fi
else
  add_check \
    "go_toolchain" \
    "FAIL" \
    "go binary not found on PATH" \
    "" \
    "Install Go (>= 1.24 recommended) and ensure 'go' is on PATH."
fi

# 3. go2lean availability (prefer `go tool go2lean`, fall back to `go2lean` on PATH)
GO2LEAN_MODE="missing"
GO2LEAN_CMD=()
GO2LEAN_DETAIL=""

if [ -n "$GO_BIN" ] && [ "$HAS_GOMOD" -eq 1 ]; then
  # Check if go.mod registers go2lean as a tool (Go 1.24+ tool directive)
  if grep -qE '^[[:space:]]*(tool[[:space:]]+)?.*go2lean' "$GOMOD_PATH" 2>/dev/null; then
    tool_path="$(cd "$TARGET_ABS" && "$GO_BIN" tool -n go2lean 2>/dev/null || true)"
    if [ -n "$tool_path" ] || (cd "$TARGET_ABS" && "$GO_BIN" tool go2lean --help >/dev/null 2>&1); then
      GO2LEAN_MODE="go-tool"
      GO2LEAN_CMD=("$GO_BIN" "tool" "go2lean")
      GO2LEAN_DETAIL="${tool_path:-go tool go2lean}"
    fi
  fi
fi

if [ "$GO2LEAN_MODE" = "missing" ]; then
  GO2LEAN_BIN="$(command -v go2lean 2>/dev/null || true)"
  if [ -n "$GO2LEAN_BIN" ]; then
    GO2LEAN_MODE="path"
    GO2LEAN_CMD=("$GO2LEAN_BIN")
    GO2LEAN_DETAIL="$GO2LEAN_BIN"
  fi
fi

if [ "$GO2LEAN_MODE" = "go-tool" ]; then
  add_check \
    "go2lean_cli" \
    "PASS" \
    "go2lean available via 'go tool go2lean'" \
    "$GO2LEAN_DETAIL"
elif [ "$GO2LEAN_MODE" = "path" ]; then
  add_check \
    "go2lean_cli" \
    "PASS" \
    "go2lean available on PATH ($GO2LEAN_DETAIL)" \
    "$GO2LEAN_DETAIL"
else
  add_check \
    "go2lean_cli" \
    "FAIL" \
    "go2lean not found via 'go tool go2lean' or PATH" \
    "" \
    "Run: go get -tool github.com/kitproj/go2lean/cmd/go2lean@latest (or install go2lean onto PATH)."
fi

# 4. Lean 4 & Lake toolchain check
LAKE_BIN="$(command -v lake 2>/dev/null || true)"
LEAN_BIN="$(command -v lean 2>/dev/null || true)"
ELAN_BIN="$(command -v elan 2>/dev/null || true)"

if [ -n "$LAKE_BIN" ] && [ -n "$LEAN_BIN" ]; then
  lake_ver="$("$LAKE_BIN" --version 2>/dev/null | head -n 1 || true)"
  lean_ver="$("$LEAN_BIN" --version 2>/dev/null | head -n 1 || true)"
  add_check \
    "lean_toolchain" \
    "PASS" \
    "Lean 4 and Lake available (${lean_ver:-lean}; ${lake_ver:-lake})" \
    "lean=$LEAN_BIN lake=$LAKE_BIN elan=${ELAN_BIN:-absent}"
else
  missing_bins=""
  [ -z "$LEAN_BIN" ] && missing_bins="lean"
  [ -z "$LAKE_BIN" ] && missing_bins="${missing_bins:+$missing_bins, }lake"
  add_check \
    "lean_toolchain" \
    "FAIL" \
    "Missing Lean 4 toolchain binary: $missing_bins" \
    "elan=${ELAN_BIN:-absent}" \
    "Install elan (Lean version manager) so 'lean' and 'lake' are on PATH: https://lean-lang.org/install/"
fi

# 5. ./lean Lake workspace check
LEAN_DIR="$TARGET_ABS/lean"
if [ -d "$LEAN_DIR" ] && { [ -f "$LEAN_DIR/lakefile.toml" ] || [ -f "$LEAN_DIR/lakefile.lean" ]; }; then
  tc_file=""
  if [ -f "$LEAN_DIR/lean-toolchain" ]; then
    tc_file="$(tr -d '\r\n' < "$LEAN_DIR/lean-toolchain")"
  fi
  add_check \
    "lean_workspace" \
    "PASS" \
    "Lean workspace initialized at ./lean (toolchain: ${tc_file:-unspecified})" \
    "$LEAN_DIR"
else
  add_check \
    "lean_workspace" \
    "WARN" \
    "No initialized Lake workspace found at ./lean" \
    "" \
    "Initialize with: go tool go2lean init"
fi

# 6. Optional uvx / lean-lsp-mcp readiness check
UVX_BIN="$(command -v uvx 2>/dev/null || true)"
if [ -n "$UVX_BIN" ]; then
  add_check \
    "lean_lsp_mcp_runtime" \
    "PASS" \
    "Optional uvx runtime available for lean-lsp-mcp ($UVX_BIN)" \
    "$UVX_BIN"
else
  add_check \
    "lean_lsp_mcp_runtime" \
    "WARN" \
    "Optional uvx runtime not found (lean-lsp-mcp interactive proving disabled; CLI verification still works)" \
    "" \
    "Install uv (provides uvx) if you want live lean-lsp-mcp diagnostics: https://docs.astral.sh/uv/"
fi

# 7. Run `go2lean needs <pkg>` dependency & modeling audit
if [ "$GO2LEAN_MODE" != "missing" ] && [ "$HAS_GOMOD" -eq 1 ]; then
  set +e
  NEEDS_OUT="$(cd "$TARGET_ABS" && "${GO2LEAN_CMD[@]}" needs "$PKG_PATTERN" 2>&1)"
  NEEDS_RC=$?
  set -e

  NEEDS_TRIMMED="$(printf '%s\n' "$NEEDS_OUT" | sed '/^[[:space:]]*$/d')"
  if [ "$NEEDS_RC" -eq 0 ]; then
    if [ -z "$NEEDS_TRIMMED" ]; then
      add_check \
        "go2lean_needs" \
        "PASS" \
        "go2lean needs $PKG_PATTERN reported 0 unmodeled calls or unsupported constructs" \
        ""
    else
      line_count="$(printf '%s\n' "$NEEDS_TRIMMED" | wc -l | tr -d ' ')"
      add_check \
        "go2lean_needs" \
        "WARN" \
        "go2lean needs $PKG_PATTERN reported $line_count line(s) of unmodeled calls or constructs" \
        "$NEEDS_TRIMMED" \
        "Isolate pure algorithmic logic from unmodeled stdlib calls before generating Lean models."
    fi
  else
    add_check \
      "go2lean_needs" \
      "WARN" \
      "go2lean needs $PKG_PATTERN exited with code $NEEDS_RC (check installed go2lean lineage/subcommands)" \
      "$NEEDS_TRIMMED" \
      "Run '${GO2LEAN_CMD[*]} --help' to verify supported subcommands or inspect package build errors."
  fi
else
  add_check \
    "go2lean_needs" \
    "WARN" \
    "Skipped 'go2lean needs $PKG_PATTERN' (requires both go.mod and go2lean)" \
    "" \
    "Install go2lean and re-run inside a Go module root."
fi

OVERALL="PASS"
if [ "$FAIL_COUNT" -gt 0 ]; then
  OVERALL="FAIL"
elif [ "$WARN_COUNT" -gt 0 ]; then
  OVERALL="WARN"
fi

if [ "$JSON_MODE" -eq 1 ]; then
  printf '{\n'
  printf '  "target_dir": "%s",\n' "$(json_escape "$TARGET_ABS")"
  printf '  "package_pattern": "%s",\n' "$(json_escape "$PKG_PATTERN")"
  printf '  "go2lean_mode": "%s",\n' "$(json_escape "$GO2LEAN_MODE")"
  printf '  "overall": "%s",\n' "$OVERALL"
  printf '  "counts": {"pass": %d, "warn": %d, "fail": %d},\n' "$PASS_COUNT" "$WARN_COUNT" "$FAIL_COUNT"
  printf '  "checks": [\n'
  total="${#CHECK_IDS[@]}"
  for ((i = 0; i < total; i++)); do
    comma=","
    [ "$i" -eq $((total - 1)) ] && comma=""
    printf '    {\n'
    printf '      "id": "%s",\n' "$(json_escape "${CHECK_IDS[$i]}")"
    printf '      "status": "%s",\n' "$(json_escape "${CHECK_STATUSES[$i]}")"
    printf '      "summary": "%s"' "$(json_escape "${CHECK_SUMMARIES[$i]}")"
    if [ -n "${CHECK_DETAILS[$i]}" ]; then
      printf ',\n      "details": "%s"' "$(json_escape "${CHECK_DETAILS[$i]}")"
    fi
    if [ -n "${CHECK_FIXES[$i]}" ]; then
      printf ',\n      "fix": "%s"' "$(json_escape "${CHECK_FIXES[$i]}")"
    fi
    printf '\n    }%s\n' "$comma"
  done
  printf '  ]\n'
  printf '}\n'
else
  GREEN='\033[1;32m'
  YELLOW='\033[1;33m'
  RED='\033[1;31m'
  NC='\033[0m'
  if [ ! -t 1 ]; then
    GREEN=''
    YELLOW=''
    RED=''
    NC=''
  fi

  printf 'go2lean Formal Verification Pre-Flight: %s (pkg: %s)\n' "$TARGET_ABS" "$PKG_PATTERN"
  printf '%s\n' '----------------------------------------------------------------'
  total="${#CHECK_IDS[@]}"
  for ((i = 0; i < total; i++)); do
    st="${CHECK_STATUSES[$i]}"
    color="$NC"
    case "$st" in
      PASS) color="$GREEN" ;;
      WARN) color="$YELLOW" ;;
      FAIL) color="$RED" ;;
    esac
    printf '  %b[%s]%b %s: %s\n' "$color" "$st" "$NC" "${CHECK_IDS[$i]}" "${CHECK_SUMMARIES[$i]}"
    if [ -n "${CHECK_DETAILS[$i]}" ] && [ "${CHECK_IDS[$i]}" = "go2lean_needs" ]; then
      printf '%s\n' "${CHECK_DETAILS[$i]}" | sed 's/^/         /'
    fi
    if [ -n "${CHECK_FIXES[$i]}" ]; then
      printf '         Fix: %s\n' "${CHECK_FIXES[$i]}"
    fi
  done
  printf '%s\n' '----------------------------------------------------------------'
  overall_color="$GREEN"
  [ "$OVERALL" = "WARN" ] && overall_color="$YELLOW"
  [ "$OVERALL" = "FAIL" ] && overall_color="$RED"
  printf 'Overall: %b%s%b (%d pass, %d warn, %d fail)\n' \
    "$overall_color" "$OVERALL" "$NC" "$PASS_COUNT" "$WARN_COUNT" "$FAIL_COUNT"
fi

if [ "$FAIL_COUNT" -gt 0 ]; then
  exit 1
fi
exit 0
