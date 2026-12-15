# `go2lean` Contracts, `GoM` Monad Semantics & Tactics Reference

This reference documents the `//lean:` contract language, the Lean 4 `GoM` monad representation, verification tactics (`go_verify`, `vcgen`, `go_auto`), differences between the `kitproj/go2lean` and `fooexec/go2lean` lineages, and `lean-lsp-mcp` configuration patterns.

---

## 1. `//lean:` Contract Directives

Contracts live directly in Go `//` comments immediately above functions, loops, or concurrent system scopes. Because they are standard Go comments, they have zero runtime cost and require no build tags.

| Directive | Placement | Meaning | Example |
| :--- | :--- | :--- | :--- |
| `//lean:requires <expr>` | Function doc block | **Precondition** assumed true on entry; callers must satisfy it. | `//lean:requires n >= 0 && len(xs) > 0` |
| `//lean:ensures <expr>` | Function doc block | **Postcondition** proven true on every normal return (`result` binds an unnamed return value; named returns use their Go names). | `//lean:ensures result >= 0 && result*result <= n` |
| `//lean:invariant <expr>` | Immediately above `for` | **Loop invariant** holding before the first iteration and preserved across every iteration. | `//lean:invariant 0 <= i && i <= len(xs)` |
| `//lean:decreases <expr>` | Immediately above `for` or recursive `func` | **Termination measure** (well-founded non-negative expression strictly decreasing per step). | `//lean:decreases n - r` |
| `//lean:system` | Concurrent entrypoint / scope | Marks a **concurrent system** context so channels, goroutines, `select`, and `sync` primitives (`Mutex`, `RWMutex`, `WaitGroup`, `Once`) are modeled for schedule exploration and deadlock/leak checks. | `//lean:system` |
| `//lean:trusted` | Function doc block | **Axiomatic trust boundary**: accepts the function's `//lean:requires`/`//lean:ensures` contract without proving the body. Flagged for manual security review. | `//lean:trusted` |

### Writing Provable Contracts: Practical Rules

1. **Always bound fixed-width arithmetic explicitly.** Go `int`, `int64`, `uint32`, etc. wrap on overflow (`math.MaxInt`, `math.MinInt`), whereas algebraic reasoning in proofs often assumes no wrap-around. State explicit bounds in `//lean:requires` (for example, `n >= 0 && n <= math.MaxInt/2` or avoiding `r*r` overflow by writing `r+1 <= n/(r+1)`).
2. **State every inductive fact in `//lean:invariant`.** A loop invariant is the *only* memory Lean carries across loop iterations. Include:
   - Index/counter bounds (`0 <= i && i <= len(xs)`).
   - Accumulator relationships (`acc == sum(xs[:i])` or `r*r <= n`).
   - Unchanged structural facts if a slice or struct is mutated in place.
3. **Guard division and slice indexing.** Every `a / b`, `a % b`, and `xs[i]` generates implicit non-panic obligations (`b != 0`, `0 <= i && i < len(xs)`). Include the prerequisite bounds in `//lean:requires` and `//lean:invariant` so `go_verify` can discharge panic-freedom automatically.
4. **Minimize `//lean:trusted` scope.** Never mark an entire business-logic function `//lean:trusted` just because one helper uses an unmodeled stdlib call. Isolate the tiny unmodeled wrapper, give it a narrow contract, document why it is trusted, and verify the calling logic formally.

### Worked Annotated Examples

#### Integer Square Root (Termination + Overflow-Safe Guard)

```go
// Isqrt returns the largest integer r such that r*r <= n.
//
//lean:requires n >= 0
//lean:ensures result >= 0 && result*result <= n && n < (result+1)*(result+1)
func Isqrt(n int) int {
	r := 0
	//lean:invariant 0 <= r && r*r <= n
	//lean:decreases n - r
	for r+1 <= n/(r+1) {
		r++
	}
	return r
}
```

#### Bounded Slice Lookup (Panic-Free Indexing)

```go
// ClampIndex clamps idx into the valid index range [0, n-1] for a non-empty length n.
//
//lean:requires n > 0
//lean:ensures 0 <= result && result < n
func ClampIndex(idx, n int) int {
	if idx < 0 {
		return 0
	}
	if idx >= n {
		return n - 1
	}
	return idx
}
```

---

## 2. `GoM` Monad Semantics & Generated Layout

`go2lean` translates Go packages into Lean 4 modules built on the `Go2Lean` library (`lean/Go2Lean/`), which formalizes Go execution semantics via the **`GoM` monad**.

### What `GoM` Models

- **Values & State:** Go primitive types (fixed-width signed/unsigned integers, booleans, strings), structs, slices (backing elements, length, capacity), maps, and pointer/heap state updates.
- **Control Flow & Effects:** Early `return`, `break`/`continue`, `defer`, error returns, and runtime **panics** (out-of-bounds indexing, nil-pointer dereference, division by zero, closed-channel send).
- **Non-Termination & Fuel:** Loops and recursion are modeled with explicit termination arguments (`//lean:decreases`) or fuel-bounded semantics so Lean's kernel remains sound and total.
- **Concurrency (`Conc.lean` / `//lean:system`):** Goroutines, buffered/unbuffered channels, `select`, and `sync` primitives (`Mutex`, `RWMutex`, `WaitGroup`, `Once`) modeled over bounded execution schedules for deadlock, goroutine-leak, and panic exploration.

### Generated Directory Separation

Running `go tool go2lean init` creates a Lake workspace under `lean/` (`lakefile.toml` or `lakefile.lean` plus `lean-toolchain`). Subsequent `gen` and `check` runs maintain a strict ownership split:

```text
<go-module-root>/
├── go.mod                      # Declares tool github.com/kitproj/go2lean/cmd/go2lean
├── mypkg/
│   └── math.go                 # Go source with //lean: annotations
└── lean/
    ├── lean-toolchain          # Pinned Lean 4 toolchain version
    ├── lakefile.toml           # Lake build manifest linking Go2Lean runtime
    └── Verify/
        ├── Gen/
        │   └── Mypkg.lean      # AUTO-GENERATED GoM models & theorem specs (do not edit)
        └── Proofs/
            └── Mypkg.lean      # DEVELOPER-OWNED proofs (preserved across re-runs of gen)
```

- **`Verify/Gen/`** is regenerated on every `go2lean gen` / `go2lean check`. Any manual edits there are overwritten.
- **`Verify/Proofs/`** receives skeleton stubs for newly translated functions and preserves existing proofs untouched.

---

## 3. Verification Tactics (`go_verify`, `vcgen`, `go_auto`, Lean 4 Core)

When completing proof obligations in `lean/Verify/Proofs/<Pkg>.lean`, follow a three-tier tactic strategy:

### Tier 1: Single-Shot Automation (`go_verify`)

`go_verify` is the custom `Go2Lean` verification tactic that unfolds the translated `GoM` program, propagates weakest preconditions through control flow and loops, and discharges standard arithmetic and bounds obligations:

```lean
theorem isqrt_spec (n : Int) (hn : n ≥ 0) : ... := by
  go_verify
```

Use `go_verify` as the default first attempt on every generated theorem stub.

### Tier 2: Explicit VC Generation (`vcgen` + `all_goals go_auto`)

When `go_verify` fails or times out, split verification condition generation from goal solving so you can see the exact subgoal that remains open:

```lean
theorem complex_spec ... := by
  vcgen
  all_goals go_auto
```

Inspect any residual goals left after `all_goals go_auto`:
- **Failed precondition on a loop or call:** Usually means a missing `//lean:requires` or `//lean:invariant` clause in Go.
- **Failed panic-freedom side condition:** Check divisor non-zero (`b != 0`), slice bounds (`0 <= i && i < len(s)`), or signed overflow bounds.
- **Failed termination subgoal:** Check that the `//lean:decreases` expression stays `>= 0` and strictly drops on every loop path (including `continue` branches).

### Tier 3: Targeted Lean 4 Tactics & Lemmas

Once a single residual mathematical subgoal is isolated (for example, nonlinear integer inequality `(r + 1) * (r + 1) > n` from `r + 1 > n / (r + 1)`):

| Tactic / Technique | Best Used For |
| :--- | :--- |
| `omega` | Linear integer (`Int` / `Nat`) arithmetic, bounds, and divisibility constraints. |
| `simp` / `dsimp` | Simplifying GoM wrappers, struct projections, slice length lemmas, and definitions. |
| `grind` | Combined congruence closure, case-splitting, and arithmetic automation in modern Lean 4. |
| `rcases` / `split` / `by_cases` | Breaking down Go `if`/`switch` branches or disjunctions in contracts. |
| `have h : ... := by ...` | Introducing an intermediate algebraic fact (especially nonlinear multiplication/division steps) before closing with `omega` or `nlinarith`. |
| Helper lemmas in `Verify/Proofs/` | Reusable algebraic or data-structure invariants shared across multiple functions in the package. |

**Rule of thumb:** Never fight a 50-line tactic script to prove a goal whose hypothesis is simply missing. First check whether strengthening `//lean:invariant` or simplifying the Go function makes the proof 1–5 lines.

---

## 4. `kitproj/go2lean` vs. `fooexec/go2lean`

`go2lean` appears in the ecosystem across two closely related repository paths and workflow styles — **`github.com/kitproj/go2lean`** (the current canonical Go module supporting Go 1.24+ `go tool`) and **`github.com/fooexec/go2lean`** (an earlier/alternate lineage emphasizing automated analysis pipelines). Use the table below to match the installed binary's commands:

| Aspect | `kitproj/go2lean` (Canonical Go Module) | `fooexec/go2lean` (Automated Analysis / Earlier Lineage) |
| :--- | :--- | :--- |
| **Installation** | `go get -tool github.com/kitproj/go2lean/cmd/go2lean@latest` (invoked via `go tool go2lean ...`) | Standalone `go2lean` binary on `PATH` (or `go install github.com/fooexec/go2lean/...`) |
| **Primary Mode** | Inline `//lean:` contracts + Lean 4 theorem proving (`Verify/Gen/` + `Verify/Proofs/`) | Automated safety pipelines (`no_panic`, overflow, concurrency search) plus contract proving |
| **Setup & Audit** | `go tool go2lean init`, `go tool go2lean needs ./...` | `go2lean init`, `go2lean needs ./...` (check `go2lean --help` for subcommand availability) |
| **Codegen & Proof Gate** | `go tool go2lean gen ./pkg`, `go tool go2lean check ./...` | `go2lean prove ./pkg`, `go2lean check ./...` |
| **Automated Bug Hunting** | `go tool go2lean explore ./pkg`, `go tool go2lean run-diff ./pkg` (version-dependent) | `go2lean run ./...` (default panic/bounds checks), `go2lean explore ./pkg` (deadlocks, goroutine leaks, sync panics), `go2lean run-diff ./pkg` |
| **Verification Output** | Lean 4 kernel check + zero-`sorry` / standard-axiom verification | Counterexample traces / concrete Go test replays + Lean proof certificates |

Always run `go tool go2lean --help` (or `go2lean --help`) during Phase 1 if a subcommand differs across versions, and inspect the exact subcommand list supported by the installed build.

---

## 5. `lean-lsp-mcp` Configuration & Security Notes

The `go-formal-verification` plugin ships a portable `mcp.json` using `oOo0oOo/lean-lsp-mcp` over `stdio`:

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
  "mcpServers": {
    "lean-lsp": {
      "type": "stdio",
      "command": "uvx",
      "args": ["lean-lsp-mcp"]
    }
  }
}
```

### Why Plugin `mcp.json` Omits `--lean-project-path ./lean`

Under Agent Plugins Specification v1.0.0 §7.2.1, a `stdio` server without an explicit `cwd` starts in the **plugin root directory** (`plugins/go-formal-verification/`), not the user's open Go repository. Passing `--lean-project-path ./lean` inside the plugin manifest would point at a nonexistent `plugins/go-formal-verification/lean` directory. Over `stdio`, `lean-lsp-mcp` automatically infers and switches Lean project roots (locating `lean-toolchain` + `lakefile.{toml,lean}`) from the file paths passed to its MCP tools.

### Project-Local or HTTP Transport Configuration

When configuring `lean-lsp-mcp` directly inside a Go repository's own IDE/client MCP settings (where `cwd` is the Go repo root) — or when running over `streamable-http`/`sse`, where an explicit project path is mandatory — pass `--lean-project-path ./lean` or `LEAN_PROJECT_PATH`:

```json
{
  "mcpServers": {
    "lean-lsp": {
      "command": "uvx",
      "args": ["lean-lsp-mcp", "--lean-project-path", "./lean"]
    }
  }
}
```

### Operational & Security Best Practices

1. **Warm Lake build first:** Run `(cd lean && lake build)` before invoking MCP tools so the Lean language server loads compiled `.olean` artifacts immediately instead of timing out on cold builds.
2. **Pin versions in sensitive environments:** Prefer pinning a reviewed PyPI release (e.g., `uvx lean-lsp-mcp==<version>`) and run `@mcp-auditor` when adding `lean-lsp-mcp` to shared or CI-adjacent developer configs.
3. **Graceful fallback:** Per Agent Plugins v1.0.0 §7.2.2, if `uvx` is absent or `lean-lsp` fails to start, clients skip the MCP server and the `go2lean-verify` skill continues to work directly via `lake build` and `go tool go2lean check ./...`.
