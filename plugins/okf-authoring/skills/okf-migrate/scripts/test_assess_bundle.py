#!/usr/bin/env python3
"""Unit tests for assess_bundle.py (stdlib unittest, zero external deps)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assess_bundle  # noqa: E402


def write_files(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


class AssessBundleTests(unittest.TestCase):
    def _scan(self, files: dict[str, str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_files(root, files)
            return assess_bundle.scan_bundle(root)

    def _rules(self, report: dict) -> list[str]:
        return [f["rule"] for f in report["findings"]]

    def test_clean_v03_bundle(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: Demo\ndescription: Clean bundle.\n---\n# Concepts\n',
                "log.md": "# Log\n\n## 2026-06-30\n* **Init**: Created bundle.\n",
                "tables/orders.md": (
                    "---\n"
                    "type: Table\n"
                    'generated: { by: "binder/0.9.0", at: "2026-06-20T10:00:00Z" }\n'
                    'verified: { by: "human:alice", at: "2026-06-25T10:00:00Z" }\n'
                    'sources:\n  - id: s1\n    resource: "https://example.com"\n    author: "service:catalog"\n'
                    "---\nBody.\n"
                ),
            }
        )
        self.assertEqual(report["counts"], {"P0": 0, "P1": 0, "P2": 0})

    def test_bare_path_field_p0(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "references/attester.py": "print('ok')\n",
                "computations/rev.md": (
                    "---\n"
                    "type: Attested Computation\n"
                    "runtime: bigquery\n"
                    "attester:\n  resource: references/attester.py\n"
                    "---\n# Computation\n```sql\nSELECT 1\n```\n"
                ),
            }
        )
        self.assertIn("B1/bare-path-field", self._rules(report))
        self.assertEqual(report["counts"]["P0"], 1)

    def test_verified_downgrade_and_incomplete_no_false_b2(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "a.md": (
                    "---\n"
                    "type: Metric\n"
                    'generated: { by: "agent/1.0", at: "2026-06-28T00:00:00Z" }\n'
                    'verified: { by: "human:alice", at: "2026-06-25T00:00:00Z" }\n'
                    "---\n"
                ),
                "b.md": (
                    "---\n"
                    "type: Metric\n"
                    'generated: { by: "agent/1.0", at: "2026-06-28T00:00:00Z" }\n'
                    "verified:\n  - by: human:alice\n  - not-a-mapping\n"
                    "---\n"
                ),
            }
        )
        a_rules = [f["rule"] for f in report["findings"] if f["file"] == "a.md"]
        b_rules = [f["rule"] for f in report["findings"] if f["file"] == "b.md"]
        self.assertIn("B2/trust-downgrade", a_rules)
        self.assertEqual(b_rules.count("S5.2/verified-incomplete"), 2)
        self.assertNotIn("B2/trust-downgrade", b_rules)

    def test_actor_validation_custom_scheme_vs_bare_string(self) -> None:
        self.assertTrue(assess_bundle.is_valid_actor("human:alice"))
        self.assertTrue(assess_bundle.is_valid_actor("human:Jane Doe"))
        self.assertTrue(assess_bundle.is_valid_actor("team:Core Platform"))
        self.assertTrue(assess_bundle.is_valid_actor("team:finance-fpa"))
        self.assertTrue(assess_bundle.is_valid_actor("service:custom-bot"))
        self.assertTrue(assess_bundle.is_valid_actor("binder/0.9.0"))
        self.assertFalse(assess_bundle.is_valid_actor("Human:bob"))
        self.assertFalse(assess_bundle.is_valid_actor("alice"))
        self.assertFalse(assess_bundle.is_valid_actor("human:"))
        self.assertFalse(assess_bundle.is_valid_actor("human:   "))
        self.assertFalse(assess_bundle.is_valid_actor("/1.0"))

        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "c.md": (
                    "---\n"
                    "type: Metric\n"
                    'generated: { by: "alice", at: "2026-06-28T00:00:00Z" }\n'
                    "---\n"
                ),
            }
        )
        self.assertIn("S7/invalid-actor", self._rules(report))

    def test_log_date_headings(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "log.md": "# Log\n\n## 2026-06-30\n* ok\n\n## June 29, 2026\n* bad\n\n## 2026-02-30\n* impossible\n",
            }
        )
        log_rules = [f["rule"] for f in report["findings"] if f["file"] == "log.md"]
        self.assertEqual(log_rules.count("S9/invalid-log-date-heading"), 2)

    def test_attested_computation_shapes_and_heading(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "bad.md": (
                    "---\n"
                    "type: Attested Computation\n"
                    "parameters:\n  sqrt_kl: '3.5'\n"
                    'executor: "process:eval"\n'
                    'attester: "process:check"\n'
                    "---\n## SQL\n```sql\nSELECT 1\n```\n"
                ),
                "unfenced.md": (
                    "---\n"
                    "type: Attested Computation\n"
                    "runtime: bigquery\n"
                    "parameters: { name: year, type: integer }\n"
                    "executor:\n  resource: /run.md\n"
                    "attester:\n  resource: /check.py\n"
                    "---\n## Computation\n\n    SELECT 1\n"
                ),
            }
        )
        bad_rules = {f["rule"] for f in report["findings"] if f["file"] == "bad.md"}
        self.assertTrue(
            {
                "S10.2/missing-runtime",
                "S10.2/parameters-not-list",
                "S10.2/executor-not-mapping",
                "S10.2/attester-not-mapping",
                "S10.3/missing-computation",
            }.issubset(bad_rules)
        )
        unfenced_rules = {f["rule"] for f in report["findings"] if f["file"] == "unfenced.md"}
        self.assertEqual(unfenced_rules, {"S10.3/un-fenced-computation"})

    def test_duplicate_yaml_keys_and_scalar_comma_tags(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "dup.md": "---\ntype: Metric\ntype: Table\n---\n",
                "tags.md": "---\ntype: Metric\ntags: sales, orders\n---\n",
            }
        )
        if assess_bundle.yaml is not None:
            dup_rules = [f["rule"] for f in report["findings"] if f["file"] == "dup.md"]
            self.assertIn("YAML/parse-error", dup_rules)
        tag_rules = [f["rule"] for f in report["findings"] if f["file"] == "tags.md"]
        self.assertIn("S11.2/scalar-comma-tags", tag_rules)

    def test_superseded_by_collision_and_non_deprecated(self) -> None:
        report = self._scan(
            {
                "index.md": '---\nokf_version: "0.3"\ntitle: T\ndescription: D\n---\n',
                "ok.md": "---\ntype: Metric\nstatus: deprecated\nsuperseded_by: /metrics/new.md\n---\n",
                "active.md": "---\ntype: Metric\nstatus: stable\nsuperseded_by: /metrics/new.md\n---\n",
                "proposal.md": "---\ntype: Change Proposal\nstatus: deprecated\nsuperseded_by: prop-042\n---\n",
            }
        )
        ok_rules = [f["rule"] for f in report["findings"] if f["file"] == "ok.md"]
        active_rules = [f["rule"] for f in report["findings"] if f["file"] == "active.md"]
        prop_rules = [f["rule"] for f in report["findings"] if f["file"] == "proposal.md"]
        self.assertEqual(ok_rules, [])
        self.assertEqual(active_rules, ["S5.4/superseded-by-non-deprecated"])
        self.assertEqual(prop_rules, ["S5.4/superseded-by-shape"])


if __name__ == "__main__":
    unittest.main()
