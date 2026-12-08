#!/usr/bin/env python3
"""Deterministic Pass-1 grader for the alan-writing-style skill (v1.3.0).

Pure Python standard library. Checks mechanical anti-AI rules and harvested
editorial defects from references/anti-ai-checklist.md and references/voice-guide.md.

Usage:
  python3 grade_deterministic.py --self-test
  python3 grade_deterministic.py --file path/to/draft.md
  cat draft.md | python3 grade_deterministic.py -
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class Violation:
    rule: str
    message: str
    match: str
    line: int


# Imperative verbs allowed in Alan's intentional short-action cadence
# (e.g. "Change the model. Version the harness. Version your skill.")
IMPERATIVE_STARTERS = {
    "add",
    "audit",
    "build",
    "capture",
    "change",
    "check",
    "commit",
    "compare",
    "cut",
    "debug",
    "define",
    "delete",
    "drop",
    "fix",
    "gate",
    "grade",
    "grow",
    "isolate",
    "keep",
    "label",
    "lock",
    "log",
    "measure",
    "move",
    "pick",
    "pin",
    "replace",
    "replay",
    "review",
    "run",
    "sample",
    "ship",
    "split",
    "start",
    "store",
    "swap",
    "tag",
    "test",
    "treat",
    "use",
    "verify",
    "version",
    "watch",
    "write",
}

BANNED_AI_WORDS = [
    "delve",
    "delves",
    "delving",
    "tapestry",
    "crucial",
    "pivotal",
    "beacon",
    "testament",
    "foster",
    "fosters",
    "fostering",
    "underscore",
    "underscores",
    "underscoring",
    "underscored",
    "interplay",
    "vibrant",
    "groundbreaking",
    "game-changer",
    "seamless",
    "seamlessly",
    "supercharge",
    "supercharges",
    "supercharging",
    "unleash",
    "unleashes",
    "unleashing",
    "revolutionize",
    "revolutionizes",
    "revolutionizing",
    "elevate",
    "elevates",
    "elevating",
    "dynamic",
    "plethora",
    "leverage",
    "leverages",
    "leveraging",
    "leveraged",
]

REGEX_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "em_or_en_dash",
        "Em-dash or en-dash found; use commas, colons, periods, or parentheses.",
        re.compile(r"[\u2014\u2013]"),
    ),
    (
        "double_hyphen_splice",
        "Double-hyphen '--' splice in prose; split into clean sentences or parentheses.",
        re.compile(r"(?:(?<=\w)--(?=\w)|\s--\s)"),
    ),
    (
        "curly_quotes",
        "Curly quotation mark found; use straight ASCII quotes.",
        re.compile(r"[\u201c\u201d\u2018\u2019]"),
    ),
    (
        "decorative_emoji",
        "Decorative emoji found; avoid emojis in titles, headings, or bullets.",
        re.compile(r"[\U0001f680\U0001f4a1\u2705\U0001f525\u2728\U0001f3af\u26a1]"),
    ),
    (
        "banned_ai_word",
        "Banned AI filler/buzzword found.",
        re.compile(
            r"\b(?:" + "|".join(re.escape(w) for w in BANNED_AI_WORDS) + r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "banned_harness_verb",
        "Buzzword verb 'harness' found (noun 'agent harness' is fine; verb cliché is not).",
        re.compile(
            r"\bharness(?:ing|ed)?\s+(?:the\s+)?(?:power|potential|capabilities|ai|value)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "verb_substitution",
        "Inflated verb substitution; prefer simple verbs (is, are, has, gives).",
        re.compile(
            r"\b(?:serves?|served|stands?|stood)\s+as\b|\bboasts?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "throat_clearing",
        "Throat-clearing opener found; cut and lead with the concrete point.",
        re.compile(
            r"\b(?:"
            r"In today's (?:fast-paced|rapidly evolving) landscape|"
            r"In this (?:article|post|section|guide) we will|"
            r"It(?:'s| is) important to (?:remember|note)|"
            r"At its core|"
            r"Without further ado"
            r")\b|^\s*Fundamentally,",
            re.IGNORECASE | re.MULTILINE,
        ),
    ),
    (
        "antithesis_skeleton",
        "Formulaic 'X, not Y' or 'Not only X, but Y' antithesis or clipped negative tail; rewrite as direct sequential actions.",
        re.compile(
            r"\bnot\s+(?:just|merely)\s+[^.!?\n]{1,60}[,;]\s*(?:it(?:'s| is)|they(?:'re| are)|but)\b"
            r"|\bnot\s+only\s+[^.!?\n]{1,90}[,;]\s*but\b"
            r"|\bnot\s+(?:a|an)\s+[A-Za-z0-9-]+\s*(?:[A-Za-z0-9-]+)?,\s*but\s+(?:a|an)\b"
            r"|\bgood\s+for\s+[^.!?\n]{1,50},\s*not\s+for\b"
            r"|\bmake(?:s)?\s+(?:a|an)\s+[^.!?\n]{1,40},\s*not\s+(?:a|an)\b"
            r"|,\s*not\s+(?:a|an)\s+(?:release gate|silver bullet|replacement|substitute|panacea|cure-all)\b"
            r"|\b(?:with\s+)?no\s+guessing\b",
            re.IGNORECASE,
        ),
    ),
    (
        "bare_type_reference",
        "Bare numbered Type reference without an inline parenthetical label (e.g. 'Type 3 (environment)').",
        re.compile(r"\bTypes?\s+\d+(?:\s*(?:,|and)\s*\d+)*(?!\s*\()"),
    ),
    (
        "portentous_triad_leadin",
        "Portentous forced-triad lead-in; use a calm, plain transition.",
        re.compile(
            r"\b(?:degrade|fail|break|stall)s?(?:\s+over\s+time)?\s+in\s+three\s+ways\s+that\b",
            re.IGNORECASE,
        ),
    ),
    (
        "clinical_nominalization",
        "Stiff clinical nominalization or passive gate; use active 2nd-person verbs and plain grit.",
        re.compile(
            r"\b(?:Two|Three|Several|Multiple)\s+operational\s+constraints\s+apply\b"
            r"|\bNothing\s+enters\s+the\s+[^.!?\n]{1,40}\s+until\b"
            r"|\bpoor\s+at\s+reproducing\s+how\s+real\s+users\s+write\b",
            re.IGNORECASE,
        ),
    ),
    (
        "noir_or_cutesy_quip",
        "Performative AI quip or noir/personification cliche; state the engineering rule plainly.",
        re.compile(
            r"\bshould\s+be\s+the\s+only\s+suspect\b"
            r"|\bExternal\s+URLs\s+break\b"
            r"|\btidies\s+the\s+bucket\b"
            r"|\bContainerization\s+buys\s+(?:you\s+)?portability\b",
            re.IGNORECASE,
        ),
    ),
    (
        "melodramatic_hypothetical",
        "Fabricated disaster-movie hypothetical; ground in relatable builder reality.",
        re.compile(
            r"\bwatch\s+(?:their|your|the)\s+agent\s+(?:approve|drain|delete|wipe|leak)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "double_negative_or_chiasmus",
        "Indirect double-negative hypothetical or rhetorical chiasmus; use direct positive 2nd-person guidance.",
        re.compile(
            r"\bIf\s+no\s+\w+\s+has\b[^.!?\n]{1,90}\buntested\b"
            r"|\bfive\s+hundred\b[^.!?\n]{1,100}\bfive\s+hundred\s+times\b",
            re.IGNORECASE,
        ),
    ),
    (
        "harsh_absolute",
        "Rigid absolute or scolding negative; reframe as a constructive effort-vs-confidence tradeoff.",
        re.compile(
            r"\bis\s+the\s+only\s+one\s+that\s+can\s+decide\b"
            r"|\bcannot\s+be\s+used\s+as\s+it\s+is\b",
            re.IGNORECASE,
        ),
    ),
    (
        "cryptic_shorthand_or_jargon_drift",
        "Cryptic shorthand, internal matrix jargon, or obvious closing tail; describe plain observable state.",
        re.compile(
            r"\bempty\s+diff\b"
            r"|\bempty\s+cell\b"
            r"|\bRecord\s+the\s+cell\b"
            r"|\breplayed\s+sweep\b"
            r"|\bOtherwise\s+you\s+cannot\s+tell\b",
            re.IGNORECASE,
        ),
    ),
    (
        "lookahead_or_count_filler",
        "Redundant count filler or brittle look-ahead chapter pointer.",
        re.compile(
            r"\btake\s+about\s+a\s+minute\b[^.!?\n]{0,40}\bused\s+in\s+three\s+places\b"
            r"|\b(?:graded\s+in|so)\s+(?:Day|Module)\s+\d+\s+Ch\.\s*\d+\b"
            r"|\b(?:Chapter|Ch\.)\s*\d+\b"
            r"|\bon\s+Day\s+\d+\b"
            r"|\bcontribute\s+in\s+two\s+ways\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stat_dump_or_exact_spreadsheet_count",
        "Context-free fraction dump or auditor-exact parenthetical count in narrative prose.",
        re.compile(
            r"\b\d+/\d+\s+(?:wins|passes)\b[^.!?\n]{0,70}\b\d+/\d+\s+(?:wins|passes)\b"
            r"|\(\d{2,4}\s+of\s+\d{2,4}\)",
            re.IGNORECASE,
        ),
    ),
    (
        "callout_visual_recap_or_bridge",
        "Repetitive Key takeaway box, redundant screenshot recap prose, or mechanical section transition.",
        re.compile(
            r"^\s*(?:\*\*)?Key\s+takeaway:(?:\*\*)?"
            r"|\bAs\s+shown\s+in\s+the\s+(?:screenshot|GIF|figure|chart)\s+above\b"
            r"|\bNow\s+that\s+we(?:'ve|\s+have)\s+covered\b",
            re.IGNORECASE | re.MULTILINE,
        ),
    ),
    (
        "anthropomorphism",
        "Anthropomorphic phrasing for model/agent output; use generates, calls, writes, or returns.",
        re.compile(
            r"\bwhat\s+the\s+agent\s+said\b"
            r"|\bhow\s+(?:it|the\s+agent)\s+felt\b"
            r"|\bits\s+final\s+argument\b",
            re.IGNORECASE,
        ),
    ),
    (
        "marketing_heading_bossy_cta_or_optimism",
        "Marketing/teaser heading, bossy micro-CTA, or generic optimistic wrap-up.",
        re.compile(
            r"\btools\s+that\s+work\s+today\b"
            r"|^\s*#+\s*What\s+is\s+next:"
            r"|^\s*#+\s*How\s+one\s+[^\n]+\s+grows\s+into\b"
            r"|\bmakes?\s+[^.!?\n]{1,50}\s+practical\b"
            r"|\bComment\s+on\s+the\s+PR\s+while\b"
            r"|\bfuture\s+of\s+[^.!?\n]{1,40}\s+is\s+bright\b",
            re.IGNORECASE | re.MULTILINE,
        ),
    ),
]


def _strip_code_fences_and_inline_code(text: str) -> str:
    """Replace fenced code blocks and inline code spans with spaces of equal length
    (preserving newlines) so line numbers remain exact and CLI flags like --env
    inside backticks never trigger prose rules.
    """
    # Mask fenced code blocks
    def _mask_newlines(match: re.Match[str]) -> str:
        return "".join("\n" if ch == "\n" else " " for ch in match.group(0))

    masked = re.sub(r"```.*?```", _mask_newlines, text, flags=re.DOTALL)
    # Mask inline backtick code spans on a single line
    masked = re.sub(r"`[^`\n]+`", _mask_newlines, masked)
    return masked


def _line_number(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _check_staccato_triples(masked_text: str) -> list[Violation]:
    """Detect 3 consecutive ultra-short declarative sentences (2-7 words ending in '.'),
    excluding imperatives, headings, bullet lines, and questions.
    """
    violations: list[Violation] = []
    for line_idx, raw_line in enumerate(masked_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith(("#", "-", "*", ">", "|", "<TODO")):
            continue
        # Split into candidate sentences preserving terminal punctuation
        parts = re.findall(r"[^.!?]+[.!?]", line)
        streak: list[str] = []
        for sent in parts:
            s = sent.strip()
            if not s.endswith("."):
                streak = []
                continue
            words = re.findall(r"[A-Za-z0-9']+", s)
            first = words[0].lower() if words else ""
            if 2 <= len(words) <= 7 and first not in IMPERATIVE_STARTERS:
                streak.append(s)
                if len(streak) == 3:
                    violations.append(
                        Violation(
                            rule="staccato_triple",
                            message="Three consecutive ultra-short declarative sentences (forced dramatic triple).",
                            match=" ".join(streak),
                            line=line_idx,
                        )
                    )
                    streak = []
            else:
                streak = []
    return violations


def _check_bold_mini_heading_spam(masked_text: str) -> list[Violation]:
    """Detect 3+ bold mini-heading lines like '**Topic:** ...' or '- **Topic:** ...'."""
    pattern = re.compile(r"^\s*(?:[-*]\s+)?\*\*[^*\n]{2,60}:\*\*")
    matches: list[tuple[int, str]] = []
    for idx, line in enumerate(masked_text.splitlines(), start=1):
        m = pattern.match(line)
        if m:
            matches.append((idx, m.group(0).strip()))
    if len(matches) >= 3:
        return [
            Violation(
                rule="bold_mini_heading_spam",
                message=f"Found {len(matches)} bold mini-heading bullets/lines ('**Topic:**'); prefer natural lists or prose.",
                match=", ".join(m for _, m in matches[:3]),
                line=matches[0][0],
            )
        ]
    return []


def grade_text(text: str) -> dict:
    """Run all deterministic Pass-1 checks on `text` and return a structured report."""
    masked = _strip_code_fences_and_inline_code(text)
    violations: list[Violation] = []

    for rule_name, msg, pattern in REGEX_RULES:
        for m in pattern.finditer(masked):
            # Ignore markdown horizontal rules or table borders for double_hyphen_splice
            if rule_name == "double_hyphen_splice":
                line_start = masked.rfind("\n", 0, m.start()) + 1
                line_end = masked.find("\n", m.end())
                line_str = masked[line_start : len(masked) if line_end == -1 else line_end].strip()
                if line_str.startswith("|") or set(line_str) <= {"-", " "}:
                    continue
            violations.append(
                Violation(
                    rule=rule_name,
                    message=msg,
                    match=m.group(0).strip(),
                    line=_line_number(masked, m.start()),
                )
            )

    violations.extend(_check_staccato_triples(masked))
    violations.extend(_check_bold_mini_heading_spam(masked))

    # Deterministic ordering
    violations.sort(key=lambda v: (v.line, v.rule, v.match))
    unique_rules = sorted({v.rule for v in violations})
    return {
        "passed": len(violations) == 0,
        "violation_count": len(violations),
        "rules_triggered": unique_rules,
        "violations": [asdict(v) for v in violations],
    }


def run_self_test(cases_path: Path) -> tuple[bool, dict]:
    """Verify Oracle=1.0 (all reference_alan pass) and Baseline Input=0.0 (all input_draft fail)."""
    data = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = data["cases"]
    oracle_passes = 0
    input_fails = 0
    details = []

    for case in cases:
        in_res = grade_text(case["input_draft"])
        ref_res = grade_text(case["reference_alan"])
        if not in_res["passed"]:
            input_fails += 1
        if ref_res["passed"]:
            oracle_passes += 1
        details.append(
            {
                "id": case["id"],
                "input_caught": not in_res["passed"],
                "input_rules": in_res["rules_triggered"],
                "oracle_passed": ref_res["passed"],
                "oracle_violations": ref_res["violations"],
            }
        )

    total = len(cases)
    oracle_rate = oracle_passes / total if total else 0.0
    input_pass_rate = (total - input_fails) / total if total else 0.0
    ok = (oracle_passes == total) and (input_fails == total)
    summary = {
        "total_cases": total,
        "oracle_passed": oracle_passes,
        "oracle_score": oracle_rate,
        "input_caught": input_fails,
        "input_pass_rate": input_pass_rate,
        "self_test_ok": ok,
        "details": details,
    }
    return ok, summary


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic Pass-1 grader for alan-writing-style."
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Validate Oracle=1.0 and Baseline Input=0.0 against cases.json.",
    )
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path(__file__).resolve().parent / "cases.json",
        help="Path to cases.json (default: sibling cases.json).",
    )
    parser.add_argument(
        "--file",
        type=str,
        help="Path to a text/markdown file to grade, or '-' for stdin.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.self_test:
        ok, summary = run_self_test(args.cases)
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            print(
                f"Self-test: Oracle = {summary['oracle_passed']}/{summary['total_cases']} "
                f"({summary['oracle_score']:.2f}), "
                f"Baseline Input pass rate = {summary['total_cases'] - summary['input_caught']}/{summary['total_cases']} "
                f"({summary['input_pass_rate']:.2f})"
            )
            for d in summary["details"]:
                in_tag = "CAUGHT" if d["input_caught"] else "MISSED!"
                or_tag = "PASS" if d["oracle_passed"] else "FAIL!"
                print(
                    f"  [{in_tag:6s} | Oracle:{or_tag:4s}] {d['id']} -> input_rules={d['input_rules']}"
                )
                if not d["oracle_passed"]:
                    for v in d["oracle_violations"]:
                        print(f"      ORACLE VIOLATION: {v}")
        return 0 if ok else 1

    if not args.file:
        parser.error("Provide --self-test or --file <path|->")

    if args.file == "-":
        text = sys.stdin.read()
    else:
        text = Path(args.file).read_text(encoding="utf-8")

    result = grade_text(text)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        status = "PASS" if result["passed"] else f"FAIL ({result['violation_count']} violation(s))"
        print(f"Pass-1 Deterministic Grade: {status}")
        for v in result["violations"]:
            print(f"  L{v['line']} [{v['rule']}] {v['message']} -> {v['match']!r}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
