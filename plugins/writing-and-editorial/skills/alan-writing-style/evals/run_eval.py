#!/usr/bin/env python3
"""Held-constant A/B SxS evaluation harness for alan-writing-style (v1.3.0).

Compares:
  - Baseline:  raw rewrite prompt without the skill
  - Treatment: exact same prompt + alan-writing-style SKILL.md and references

Grades every output with:
  1. Deterministic Pass-1 grader (grade_deterministic.py)
  2. Blind pairwise LLM-as-Judge (position-randomized A/B) against each case's
     rubric_checks and reference_alan anchor.

Requires a live model backend via google-genai (Vertex AI ADC or GEMINI_API_KEY).
Never simulates or mocks LLM responses.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from grade_deterministic import grade_text, run_self_test

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CASES = Path(__file__).resolve().parent / "cases.json"

BASE_SYSTEM_PROMPT = (
    "You are an expert technical editor. Rewrite the provided draft according to the "
    "user's instructions. Return only the rewritten prose with no preamble, explanation, "
    "or markdown code fences."
)


def load_skill_bundle(skill_dir: Path) -> str:
    """Load SKILL.md and all reference markdown files in canonical order."""
    parts = [
        skill_dir / "SKILL.md",
        skill_dir / "references" / "voice-guide.md",
        skill_dir / "references" / "anti-ai-checklist.md",
        skill_dir / "references" / "exemplars.md",
    ]
    chunks: list[str] = []
    for p in parts:
        if not p.exists():
            raise FileNotFoundError(f"Expected skill file missing: {p}")
        chunks.append(f"=== FILE: {p.relative_to(skill_dir)} ===\n{p.read_text(encoding='utf-8')}")
    return "\n\n".join(chunks)


def resolve_gcloud_project() -> str | None:
    for env_key in ("GOOGLE_CLOUD_PROJECT", "VERTEX_PROJECT", "GCLOUD_PROJECT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    try:
        out = subprocess.check_output(
            ["gcloud", "config", "get-value", "project"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        return out if out and out != "(unset)" else None
    except Exception:
        return None


def build_client(backend: str, project: str | None, location: str) -> tuple[Any, str]:
    """Initialize a live google.genai.Client or raise a clear diagnostic error."""
    try:
        from google import genai
    except ImportError as exc:
        raise RuntimeError(
            "google-genai SDK is not installed. Install with: pip install google-genai"
        ) from exc

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    if backend == "apikey" or (backend == "auto" and api_key):
        if not api_key:
            raise RuntimeError("backend=apikey requested, but GEMINI_API_KEY is not set.")
        return genai.Client(api_key=api_key), "gemini-api-key"

    if backend in ("vertex", "auto"):
        resolved_project = project or resolve_gcloud_project()
        if not resolved_project:
            raise RuntimeError(
                "No live model credentials found: GEMINI_API_KEY is unset and no GCP project "
                "was detected via --project, GOOGLE_CLOUD_PROJECT, or gcloud config."
            )
        client = genai.Client(vertexai=True, project=resolved_project, location=location)
        return client, f"vertexai ({location})"

    raise RuntimeError(f"Unsupported backend: {backend}")


def call_model_with_retry(
    client: Any,
    *,
    model: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.3,
    response_mime_type: str | None = None,
    max_attempts: int = 3,
) -> str:
    from google.genai import types

    config_kwargs: dict[str, Any] = {
        "system_instruction": system_instruction,
        "temperature": temperature,
    }
    if response_mime_type:
        config_kwargs["response_mime_type"] = response_mime_type

    last_err: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = client.models.generate_content(
                model=model,
                contents=user_prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            text = (resp.text or "").strip()
            if not text:
                raise RuntimeError(f"Empty response from model {model}")
            return text
        except Exception as exc:
            last_err = exc
            if attempt < max_attempts:
                time.sleep(2.0 * attempt)
    raise RuntimeError(f"Model call failed after {max_attempts} attempts ({model}): {last_err}") from last_err


def build_user_prompt(case: dict[str, Any]) -> str:
    return f"{case['prompt']}\n\nDraft to rewrite:\n{case['input_draft']}"


def build_judge_prompt(
    case: dict[str, Any],
    cand_a: str,
    cand_b: str,
) -> str:
    rubric_lines = "\n".join(f"{idx}. {r}" for idx, r in enumerate(case["rubric_checks"], start=1))
    removed_lines = "\n".join(f"- {p}" for p in case["expected_patterns_removed"])
    return f"""You are a blind editorial evaluator comparing two rewrites (Candidate A vs Candidate B) for a developer-facing technical writing task.

TASK PROMPT:
{case['prompt']}

ORIGINAL INPUT DRAFT (contains the defects to fix):
{case['input_draft']}

DEFECTS THAT MUST BE REMOVED:
{removed_lines}

CASE RUBRIC CHECKS (score each check true/false for A and B):
{rubric_lines}

GOLD REFERENCE (target human voice and editorial bar):
{case['reference_alan']}

--- CANDIDATE A ---
{cand_a}

--- CANDIDATE B ---
{cand_b}

Evaluate strictly on:
1. Removal of all listed AI/editorial defects (without keeping the same cliché skeleton).
2. Authentic Pragmatic Builder voice: plain engineering verbs, subtle human warmth without forced AI wit, zero em-dashes or AI buzzwords, concrete specifics preserved.
3. Exact satisfaction of every rubric check.

Return ONLY valid JSON with this exact schema:
{{
  "winner": "A" | "B" | "tie",
  "score_a": <integer 1-10>,
  "score_b": <integer 1-10>,
  "rubric_hits_a": [<bool>, ...],
  "rubric_hits_b": [<bool>, ...],
  "remaining_gaps_a": "<short list of any flaws remaining in A, or 'none'>",
  "remaining_gaps_b": "<short list of any flaws remaining in B, or 'none'>",
  "rationale": "<2-3 concise sentences explaining the verdict>"
}}
"""


def judge_pair(
    client: Any,
    judge_model: str,
    case: dict[str, Any],
    baseline_text: str,
    treatment_text: str,
) -> dict[str, Any]:
    # Deterministic 50/50 blind flip per case ID
    digest = hashlib.sha256(case["id"].encode("utf-8")).digest()
    treatment_is_a = (digest[0] % 2) == 0

    cand_a = treatment_text if treatment_is_a else baseline_text
    cand_b = baseline_text if treatment_is_a else treatment_text

    raw = call_model_with_retry(
        client,
        model=judge_model,
        system_instruction=(
            "You are a strict, impartial blind pairwise editorial judge. "
            "Output strictly valid JSON matching the requested schema."
        ),
        user_prompt=build_judge_prompt(case, cand_a, cand_b),
        temperature=0.0,
        response_mime_type="application/json",
    )

    # Strip accidental markdown fence if model wrapped JSON
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
    parsed = json.loads(cleaned)

    raw_winner = str(parsed.get("winner", "tie")).strip().upper()
    if raw_winner == "A":
        unblinded_winner = "treatment" if treatment_is_a else "baseline"
    elif raw_winner == "B":
        unblinded_winner = "baseline" if treatment_is_a else "treatment"
    else:
        unblinded_winner = "tie"

    n_rubric = len(case["rubric_checks"])
    hits_a = list(parsed.get("rubric_hits_a", []))[:n_rubric]
    hits_b = list(parsed.get("rubric_hits_b", []))[:n_rubric]

    if treatment_is_a:
        score_treatment, score_baseline = parsed.get("score_a", 0), parsed.get("score_b", 0)
        hits_treatment, hits_baseline = hits_a, hits_b
        gaps_treatment, gaps_baseline = parsed.get("remaining_gaps_a", ""), parsed.get("remaining_gaps_b", "")
    else:
        score_treatment, score_baseline = parsed.get("score_b", 0), parsed.get("score_a", 0)
        hits_treatment, hits_baseline = hits_b, hits_a
        gaps_treatment, gaps_baseline = parsed.get("remaining_gaps_b", ""), parsed.get("remaining_gaps_a", "")

    return {
        "treatment_position": "A" if treatment_is_a else "B",
        "winner": unblinded_winner,
        "score_baseline": score_baseline,
        "score_treatment": score_treatment,
        "rubric_hits_baseline": hits_baseline,
        "rubric_hits_treatment": hits_treatment,
        "remaining_gaps_baseline": gaps_baseline,
        "remaining_gaps_treatment": gaps_treatment,
        "rationale": parsed.get("rationale", ""),
    }


def evaluate_case(
    client: Any,
    model: str,
    judge_model: str | None,
    skill_system_prompt: str,
    case: dict[str, Any],
) -> dict[str, Any]:
    user_prompt = build_user_prompt(case)

    baseline_text = call_model_with_retry(
        client,
        model=model,
        system_instruction=BASE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.3,
    )
    treatment_text = call_model_with_retry(
        client,
        model=model,
        system_instruction=skill_system_prompt,
        user_prompt=user_prompt,
        temperature=0.3,
    )

    det_input = grade_text(case["input_draft"])
    det_baseline = grade_text(baseline_text)
    det_treatment = grade_text(treatment_text)
    det_oracle = grade_text(case["reference_alan"])

    judge_res = None
    if judge_model:
        judge_res = judge_pair(client, judge_model, case, baseline_text, treatment_text)

    return {
        "id": case["id"],
        "category": case["category"],
        "det_input": det_input,
        "det_baseline": det_baseline,
        "det_treatment": det_treatment,
        "det_oracle": det_oracle,
        "baseline_output": baseline_text,
        "treatment_output": treatment_text,
        "judge": judge_res,
    }


def render_markdown_report(
    *,
    model: str,
    judge_model: str | None,
    backend_desc: str,
    self_test_summary: dict[str, Any],
    results: list[dict[str, Any]],
) -> str:
    n = len(results)
    base_pass = sum(1 for r in results if r["det_baseline"]["passed"])
    treat_pass = sum(1 for r in results if r["det_treatment"]["passed"])
    base_viols = sum(r["det_baseline"]["violation_count"] for r in results)
    treat_viols = sum(r["det_treatment"]["violation_count"] for r in results)

    lines: list[str] = [
        "# `alan-writing-style` v1.3.0 — Held-Constant A/B Evaluation Report",
        "",
        f"- **Timestamp (UTC):** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')}",
        f"- **Backend:** `{backend_desc}`",
        f"- **Generation Model (held constant across A/B):** `{model}` (temperature `0.3`)",
        f"- **Blind Pairwise Judge Model:** `{judge_model or 'disabled'}` (temperature `0.0`, 50/50 position-randomized)",
        f"- **Cases Evaluated:** {n}",
        f"- **Deterministic Grader Self-Test:** Oracle `{self_test_summary['oracle_passed']}/{self_test_summary['total_cases']}` ({self_test_summary['oracle_score']:.2f}), Input `{self_test_summary['total_cases'] - self_test_summary['input_caught']}/{self_test_summary['total_cases']}` ({self_test_summary['input_pass_rate']:.2f})",
        "",
        "## Headline Results",
        "",
        "| Metric | Input Draft | Baseline (No Skill) | Treatment (`alan-writing-style` v1.3.0) | Oracle (`reference_alan`) |",
        "|---|---:|---:|---:|---:|",
        f"| Deterministic Pass-1 Rate | 0/{n} (0%) | {base_pass}/{n} ({100*base_pass/n:.0f}%) | **{treat_pass}/{n} ({100*treat_pass/n:.0f}%)** | {n}/{n} (100%) |",
        f"| Total Deterministic Violations | {sum(r['det_input']['violation_count'] for r in results)} | {base_viols} | **{treat_viols}** | 0 |",
    ]

    if judge_model:
        wins_t = sum(1 for r in results if r["judge"] and r["judge"]["winner"] == "treatment")
        wins_b = sum(1 for r in results if r["judge"] and r["judge"]["winner"] == "baseline")
        ties = sum(1 for r in results if r["judge"] and r["judge"]["winner"] == "tie")
        avg_b = sum(r["judge"]["score_baseline"] for r in results if r["judge"]) / n
        avg_t = sum(r["judge"]["score_treatment"] for r in results if r["judge"]) / n
        rub_b_hits = sum(sum(1 for h in r["judge"]["rubric_hits_baseline"] if h) for r in results if r["judge"])
        rub_t_hits = sum(sum(1 for h in r["judge"]["rubric_hits_treatment"] if h) for r in results if r["judge"])
        rub_total = sum(len(r["judge"]["rubric_hits_treatment"]) for r in results if r["judge"])
        lines.extend(
            [
                f"| Blind SxS Judge Win Rate | - | {wins_b}/{n} | **{wins_t}/{n}** (ties: {ties}) | - |",
                f"| Blind Judge Mean Score (1-10) | - | {avg_b:.2f} | **{avg_t:.2f}** (+{avg_t - avg_b:.2f}) | - |",
                f"| Rubric Checks Satisfied | - | {rub_b_hits}/{rub_total} ({100*rub_b_hits/max(1,rub_total):.0f}%) | **{rub_t_hits}/{rub_total} ({100*rub_t_hits/max(1,rub_total):.0f}%)** | - |",
            ]
        )

    lines.extend(
        [
            "",
            "## Per-Case Breakdown",
            "",
            "| Case | Baseline Det | Treatment Det | Blind Judge Winner | Score (Base -> Treat) | Treatment Remaining Violations / Gaps |",
            "|---|---|---|---|---|---|",
        ]
    )

    for r in results:
        b_det = "PASS" if r["det_baseline"]["passed"] else f"FAIL ({','.join(r['det_baseline']['rules_triggered'])})"
        t_det = "PASS" if r["det_treatment"]["passed"] else f"FAIL ({','.join(r['det_treatment']['rules_triggered'])})"
        if r["judge"]:
            winner = r["judge"]["winner"].upper()
            scores = f"{r['judge']['score_baseline']} -> {r['judge']['score_treatment']}"
            gaps = r["judge"]["remaining_gaps_treatment"] or "none"
        else:
            winner = "n/a"
            scores = "n/a"
            gaps = "none" if r["det_treatment"]["passed"] else ", ".join(r["det_treatment"]["rules_triggered"])
        lines.append(f"| `{r['id']}` | {b_det} | {t_det} | **{winner}** | {scores} | {gaps.replace('|', '/')} |")

    # Highlight remaining gaps in Treatment
    gap_cases = [
        r
        for r in results
        if (not r["det_treatment"]["passed"])
        or (r["judge"] and (r["judge"]["winner"] != "treatment" or r["judge"]["score_treatment"] < 9))
    ]
    lines.extend(["", "## Remaining Gaps & Diagnostic Notes", ""])
    if not gap_cases:
        lines.append("All treatment outputs passed 100% of deterministic checks and won blind SxS with >= 9/10.")
    else:
        for r in gap_cases:
            lines.append(f"### `{r['id']}` ({r['category']})")
            if not r["det_treatment"]["passed"]:
                viols = "; ".join(f"[{v['rule']}] {v['match']!r}" for v in r["det_treatment"]["violations"])
                lines.append(f"- **Deterministic violations in Treatment:** {viols}")
            if r["judge"]:
                lines.append(
                    f"- **Blind SxS verdict:** {r['judge']['winner']} "
                    f"(Baseline {r['judge']['score_baseline']}/10 vs Treatment {r['judge']['score_treatment']}/10)"
                )
                lines.append(f"- **Judge rationale:** {r['judge']['rationale']}")
                lines.append(f"- **Treatment gaps noted:** {r['judge']['remaining_gaps_treatment']}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run held-constant A/B eval for alan-writing-style.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES, help="Path to cases.json")
    parser.add_argument("--model", default="gemini-2.5-flash", help="Generation model (held constant)")
    parser.add_argument(
        "--judge-model",
        default="gemini-2.5-pro",
        help="Independent blind SxS judge model (pass 'none' to disable)",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "vertex", "apikey"),
        default="auto",
        help="Model backend selection",
    )
    parser.add_argument("--project", default=None, help="GCP project for Vertex AI backend")
    parser.add_argument("--location", default="global", help="Vertex AI location (default: global)")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker count")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on number of cases")
    parser.add_argument("--output", type=Path, default=Path("alan_style_eval_report.md"), help="Markdown report path")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional raw JSON results path")
    args = parser.parse_args()

    # Gate 0: Deterministic self-test must pass before spending tokens
    ok, self_test_summary = run_self_test(args.cases)
    if not ok:
        print(
            f"ERROR: Deterministic grader self-test failed! "
            f"Oracle={self_test_summary['oracle_passed']}/{self_test_summary['total_cases']}, "
            f"Input caught={self_test_summary['input_caught']}/{self_test_summary['total_cases']}",
            file=sys.stderr,
        )
        return 2

    try:
        client, backend_desc = build_client(args.backend, args.project, args.location)
    except Exception as exc:
        print(f"ERROR: Live model runner unavailable: {exc}", file=sys.stderr)
        return 3

    skill_bundle = load_skill_bundle(SKILL_DIR)
    skill_system_prompt = (
        "You are an expert technical editor strictly following the `alan-writing-style` skill "
        "specification and references below. Apply both Pass 1 (mechanical anti-AI rules) and "
        "Pass 2 (structural surgery and Pragmatic Builder voice calibration). Return only the "
        "rewritten prose with no preamble, explanation, or markdown code fences.\n\n"
        + skill_bundle
    )

    cases = json.loads(args.cases.read_text(encoding="utf-8"))["cases"]
    if args.limit > 0:
        cases = cases[: args.limit]

    judge_model = None if args.judge_model.lower() == "none" else args.judge_model
    print(
        f"Running held-constant A/B eval: {len(cases)} cases | model={args.model} | "
        f"judge={judge_model} | backend={backend_desc}"
    )

    results_by_id: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(evaluate_case, client, args.model, judge_model, skill_system_prompt, c): c["id"]
            for c in cases
        }
        for fut in concurrent.futures.as_completed(futs):
            cid = futs[fut]
            res = fut.result()
            results_by_id[cid] = res
            b_flag = "PASS" if res["det_baseline"]["passed"] else f"FAIL({res['det_baseline']['violation_count']})"
            t_flag = "PASS" if res["det_treatment"]["passed"] else f"FAIL({res['det_treatment']['violation_count']})"
            j_str = ""
            if res["judge"]:
                j_str = (
                    f" | judge={res['judge']['winner']} "
                    f"({res['judge']['score_baseline']}->{res['judge']['score_treatment']})"
                )
            print(f"  done {cid}: det base={b_flag} treat={t_flag}{j_str}")

    ordered_results = [results_by_id[c["id"]] for c in cases]
    report_md = render_markdown_report(
        model=args.model,
        judge_model=judge_model,
        backend_desc=backend_desc,
        self_test_summary=self_test_summary,
        results=ordered_results,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report_md, encoding="utf-8")
    print(f"\nWrote Markdown report: {args.output}")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "model": args.model,
            "judge_model": judge_model,
            "backend": backend_desc,
            "self_test": self_test_summary,
            "results": ordered_results,
        }
        args.json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Wrote JSON dump: {args.json_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
