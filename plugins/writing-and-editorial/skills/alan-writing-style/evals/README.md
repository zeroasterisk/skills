# `alan-writing-style` Evaluation Suite

Reproducible deterministic + held-constant A/B evaluation suite for `alan-writing-style` (`v1.3.0`).

## Contents

- `cases.json`: 12 sanitized evaluation cases distilled from real manual editorial passes, pairing AI-sounding `input_draft` samples with `reference_alan` gold rewrites and explicit `rubric_checks`.
- `grade_deterministic.py`: Pure Python stdlib Pass-1 grader covering mechanical anti-AI rules (em/en-dashes, curly quotes, banned AI words, antithesis skeletons, bare `Type N` references, clinical nominalizations, noir/cutesy quips, portentous triads, look-ahead chapter sprawl, bossy micro-CTAs, staccato triples, and more).
- `run_eval.py`: Held-constant A/B side-by-side harness (`Baseline: raw prompt` vs `Treatment: exact same prompt + SKILL.md + references`) with deterministic grading and a position-randomized blind pairwise LLM-as-judge.

## Quickstart

### 1. Verify the Deterministic Grader (`Oracle = 1.0`, `Input = 0.0`)

```bash
python3 plugins/writing-and-editorial/skills/alan-writing-style/evals/grade_deterministic.py --self-test
```

### 2. Grade Any Draft File Deterministically

```bash
python3 plugins/writing-and-editorial/skills/alan-writing-style/evals/grade_deterministic.py --file path/to/draft.md
```

Or pass `--json` for machine-readable CI output, or `--file -` to read from stdin.

### 3. Run the Live Held-Constant A/B Eval

Requires `google-genai` (`pip install google-genai`) and either Vertex AI Application Default Credentials (`gcloud auth application-default login` + `GOOGLE_CLOUD_PROJECT`) or `GEMINI_API_KEY`.

```bash
python3 plugins/writing-and-editorial/skills/alan-writing-style/evals/run_eval.py \
  --model gemini-2.5-flash \
  --judge-model gemini-2.5-pro \
  --output /tmp/alan_style_eval_report.md
```

Use `--judge-model none` to run only generation + deterministic Pass-1 grading, or `--limit 3` for a quick smoke check.
