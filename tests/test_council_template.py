"""Tests for the run_workflow template embedded in the council skill's harness reference."""

import ast
import importlib.util
import os
import pathlib
import re
import tempfile
import unittest

HARNESS = (
    pathlib.Path(__file__).resolve().parent.parent
    / "plugins/council/skills/council/references/jetski-harness.md"
)


def template_source() -> str:
    blocks = re.findall(
        r"```python\n(.*?)```", HARNESS.read_text(encoding="utf-8"), re.DOTALL
    )
    assert len(blocks) == 1, "expected one python block in jetski-harness.md"
    return blocks[0]


def sample_v2_roster() -> dict:
    return {
        "version": 2,
        "default_preset": "balanced",
        "presets": {
            "balanced": {
                "aliases": ["default", "standard"],
                "seats": [
                    {"label": "P1 High", "type_name": "p1-high", "family": "primary", "model_id": "p1-h", "quota_bucket": "b-p1"},
                    {"label": "ExtA High", "type_name": "ext-a-high", "family": "ext", "model_id": "ea-h", "quota_bucket": "b-ext"},
                    {"label": "ExtB Med", "type_name": "ext-b-med", "family": "ext", "model_id": "eb-m", "quota_bucket": "b-ext"},
                ],
                "fallbacks": [
                    {"label": "P2 High", "type_name": "p2-high", "family": "primary", "model_id": "p2-h", "quota_bucket": "b-p2"},
                    {"label": "P3 High", "type_name": "p3-high", "family": "primary", "model_id": "p3-h", "quota_bucket": "b-p2"},
                ],
                "policy": {
                    "min_distinct_models": 3,
                    "min_distinct_families": 2,
                    "primary_family": "primary",
                    "min_external_seats": 1,
                    "max_same_model": 1,
                    "allow_degraded_pass": False,
                },
            },
            "heavy": {
                "aliases": ["deep", "big"],
                "seats": [
                    {"label": "P1 XHigh", "type_name": "p1-xh", "family": "primary", "model_id": "p1-xh", "quota_bucket": "b-p1"},
                    {"label": "ExtA Max", "type_name": "ext-a-max", "family": "ext", "model_id": "ea-x", "quota_bucket": "b-ext"},
                    {"label": "ExtB Max", "type_name": "ext-b-max", "family": "ext", "model_id": "eb-x", "quota_bucket": "b-ext"},
                ],
                "policy": {
                    "min_distinct_models": 3,
                    "min_distinct_families": 2,
                    "primary_family": "primary",
                    "min_external_seats": 1,
                    "max_same_model": 1,
                    "allow_degraded_pass": False,
                },
            },
            "single": {
                "aliases": ["1p"],
                "seats": [
                    {"label": "P1 High", "type_name": "p1-high", "family": "primary", "model_id": "p1-h", "quota_bucket": "b-p1"},
                    {"label": "P2 High", "type_name": "p2-high", "family": "primary", "model_id": "p2-h", "quota_bucket": "b-p2"},
                    {"label": "P3 High", "type_name": "p3-high", "family": "primary", "model_id": "p3-h", "quota_bucket": "b-p2"},
                ],
                "policy": {
                    "min_distinct_models": 3,
                    "min_distinct_families": 1,
                    "primary_family": "primary",
                    "min_external_seats": 0,
                    "max_same_model": 1,
                    "allow_degraded_pass": False,
                },
            },
        },
    }


class CouncilTemplateTest(unittest.TestCase):
    def setUp(self):
        agents_tmp = tempfile.TemporaryDirectory()
        workspace_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(agents_tmp.cleanup)
        self.addCleanup(workspace_tmp.cleanup)
        self.agents = pathlib.Path(agents_tmp.name)
        self.workspace = pathlib.Path(workspace_tmp.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.workspace)
        src = template_source()
        helpers = src[src.index("READ_ONLY_TOOLS") : src.index("roster_path = Path.home()")]
        home_agents = 'Path.home() / ".gemini" / "config" / "agents"'
        self.assertEqual(
            helpers.count(home_agents),
            1,
            "template moved; the test must not read ~/.gemini",
        )
        helpers = helpers.replace(home_agents, f"Path({str(self.agents)!r})")
        module_file = self.workspace / "council_template.py"
        module_file.write_text(
            "import json\nimport re\nfrom pathlib import Path\nlogs = []\nlog = logs.append\n"
            + helpers,
            encoding="utf-8",
        )
        spec = importlib.util.spec_from_file_location("council_template", module_file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.ns = vars(module)

    def agent(self, name, text, where=None):
        path = (where or self.agents) / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def vet(self, **seat):
        return self.ns["vet"]({"label": "L", **seat})

    def test_template_compiles_with_top_level_await(self):
        compile(
            template_source(), "template", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
        )

    def test_read_only_seat_accepts_read_file_and_legacy_view_file(self):
        self.agent(
            "ro_new",
            "---\nname: ro_new\nmodel: pro\ntools:\n  - read_file\n---\n",
        )
        self.agent(
            "ro_old",
            "---\nname: ro_old\nmodel: pro  # pinned\ntools:\n  - view_file\n  - grep_search\n---\n",
        )
        for name in ("ro_new", "ro_old"):
            with self.subTest(name=name):
                seat = self.vet(type_name=name)
                self.assertEqual((seat["type_name"], seat["tier"]), (name, "pro"))

    def test_workspace_agents_dir_is_checked(self):
        self.agent(
            "ws",
            "---\nname: ws\ntools: [read_file]\n---\n",
            self.workspace / ".agents/agents",
        )
        self.assertEqual(self.vet(type_name="ws")["type_name"], "ws")

    def test_dashes_inside_frontmatter_do_not_end_it(self):
        self.agent(
            "dash", "---\nname: d\ndescription: a --- b\ntools: [view_file]\n---\n"
        )
        self.assertEqual(self.vet(type_name="dash")["type_name"], "dash")

    def test_unsafe_seats_become_research(self):
        cases = {
            "rw": "---\nname: rw\ntools: [view_file, run_command]\n---\n",
            "mcp": "---\nname: m\ntools: [view_file]\nmcpServers:\n  - name: writer\n---\n",
            "skills": "---\nname: s\ntools: [view_file]\nskills:\n  - skills/x\n---\n",
            "wrapped": "---\nname: w\ntools: [view_file,\n  run_command]\n---\n",
            "notools": "---\nname: n\n---\n",
            "nofm": "no frontmatter\n",
            "comment": "---\nname: c\ntools:\n  - view_file\n# note\n  - run_command\n---\n",
            "split": "---\nname: s\ntools:\n  - view_file\n  -\n    run_command\n---\n",
        }
        for name, text in cases.items():
            self.agent(name, text)
        for name in [*cases, "missing", "self", "browser"]:
            with self.subTest(seat=name):
                seat = self.vet(type_name=name)
                self.assertEqual(seat["type_name"], "research")
                self.assertEqual(seat["label"], "L; substituted research")

    def test_unverified_seat_runs_only_when_allowed(self):
        seat = self.vet(type_name="missing", allow_unverified=True)
        self.assertEqual(seat["type_name"], "missing")
        self.assertIn("tools unverified", seat["label"])

    def test_declarative_agent_json_verified_read_only(self):
        jpath = self.agents / "pinned-seat" / "agent.json"
        jpath.parent.mkdir(parents=True, exist_ok=True)
        jpath.write_text(
            '{"config":{"agentConfig":{"mixinConfig":{"tools":[{"name":"read_file","builtin":true},{"name":"send_message","builtin":true}]},'
            '"customizationDiscovery":{"mcp":{"inheritUser":false}},'
            '"cascadeConfig":{"plannerConfig":{"planModel":"custom-pin"}}}}}',
            encoding="utf-8",
        )
        seat = self.vet(type_name="pinned-seat")
        self.assertEqual((seat["type_name"], seat["tier"]), ("pinned-seat", "custom-pin"))

    def test_declarative_agent_json_with_write_tool_rejected(self):
        jpath = self.agents / "bad-json" / "agent.json"
        jpath.parent.mkdir(parents=True, exist_ok=True)
        jpath.write_text(
            '{"config":{"agentConfig":{"mixinConfig":{"tools":[{"name":"read_file","builtin":true},{"name":"run_command","builtin":true}]},'
            '"customizationDiscovery":{"mcp":{"inheritUser":false}}}}}',
            encoding="utf-8",
        )
        seat = self.vet(type_name="bad-json")
        self.assertEqual(seat["type_name"], "research")

    def test_resolve_roster_v2_default_alias_and_unknown(self):
        resolve = self.ns["resolve_roster"]
        roster = sample_v2_roster()
        key, seats, fbs, policy = resolve(roster)
        self.assertEqual(key, "balanced")
        self.assertEqual(len(seats), 3)
        self.assertEqual(len(fbs), 2)
        self.assertEqual(policy["min_external_seats"], 1)

        key_heavy, seats_heavy, _, _ = resolve(roster, preset_name="DEEP")
        self.assertEqual(key_heavy, "heavy")
        self.assertEqual(seats_heavy[0]["type_name"], "p1-xh")

        with self.assertRaises(ValueError):
            resolve(roster, preset_name="nonexistent")

    def test_resolve_roster_v1_backward_compat(self):
        resolve = self.ns["resolve_roster"]
        v1 = {
            "version": 1,
            "seats": [{"label": "A", "type_name": "a"}],
            "fallback": {"label": "FB", "type_name": "fb"},
        }
        key, seats, fbs, _ = resolve(v1)
        self.assertEqual(key, "default")
        self.assertEqual([s["type_name"] for s in seats], ["a"])
        self.assertEqual([f["type_name"] for f in fbs], ["fb"])

    def test_fallback_replaces_single_primary_without_losing_diversity(self):
        _, seats, fbs, policy = self.ns["resolve_roster"](sample_v2_roster())
        err = RuntimeError("RESOURCE_EXHAUSTED (code 429): Individual quota reached. Resets in 2h10m.")
        plan, resets = self.ns["plan_fallbacks"](seats, [err, {"score": "8/10"}, {"score": "8/10"}], fbs, policy)
        self.assertEqual(list(plan.keys()), [0])
        self.assertEqual(plan[0]["type_name"], "p2-high")
        self.assertEqual(resets, ["b-p1: resets in 2h10m"])

    def test_shared_external_quota_exhaustion_skips_useless_fallbacks_and_blocks_gate(self):
        _, seats, fbs, policy = self.ns["resolve_roster"](sample_v2_roster())
        err = RuntimeError("RESOURCE_EXHAUSTED (code 429): Individual quota reached. Resets in 3h0m13s.")
        plan, resets = self.ns["plan_fallbacks"](seats, [{"score": "9.5/10"}, err, err], fbs, policy)
        self.assertEqual(plan, {})
        self.assertEqual(resets, ["b-ext: resets in 3h0m13s"])

        div = self.ns["evaluate_diversity"]([seats[0]], 3, policy, 0, resets)
        self.assertTrue(div["degraded"])
        self.assertFalse(div["met"])
        self.assertFalse(div["can_pass_gate"])
        self.assertEqual(div["external_seats"], 0)

    def test_same_bucket_fallback_skipped_on_individual_quota(self):
        _, seats, _, policy = self.ns["resolve_roster"](sample_v2_roster())
        same_bucket_fb = {"label": "ExtC", "type_name": "ext-c", "family": "ext", "model_id": "ec", "quota_bucket": "b-ext"}
        other_bucket_fb = {"label": "P2", "type_name": "p2-high", "family": "primary", "model_id": "p2-h", "quota_bucket": "b-p2"}
        err = RuntimeError("Individual quota reached. Resets in 1h.")
        plan, _ = self.ns["plan_fallbacks"](
            seats,
            [{"score": "8/10"}, err, {"score": "8/10"}],
            [same_bucket_fb, other_bucket_fb],
            policy,
        )
        self.assertEqual(plan[1]["type_name"], "p2-high")

    def test_single_fallback_is_never_duplicated_beyond_max_same_model(self):
        _, seats, _, policy = self.ns["resolve_roster"](sample_v2_roster())
        only_one = [{"label": "Solo", "type_name": "solo", "family": "primary", "model_id": "solo", "quota_bucket": "b-solo"}]
        err = RuntimeError("transient error")
        # Even with allow_degraded_flag=True, Solo must only be assigned once.
        plan, _ = self.ns["plan_fallbacks"](seats, [err, err, err], only_one, policy, allow_degraded_flag=True)
        self.assertEqual(len(plan), 1)

    def test_explicit_empty_preset_fallbacks_does_not_inherit_top_level(self):
        roster = sample_v2_roster()
        roster["fallbacks"] = [{"label": "Top", "type_name": "top-fb", "family": "primary", "model_id": "top"}]
        roster["presets"]["single"]["fallbacks"] = []
        _, _, fbs, _ = self.ns["resolve_roster"](roster, preset_name="single")
        self.assertEqual(fbs, [])

    def test_explicit_single_family_preset_meets_diversity(self):
        _, seats, _, policy = self.ns["resolve_roster"](sample_v2_roster(), preset_name="1p")
        div = self.ns["evaluate_diversity"](seats, 3, policy)
        self.assertTrue(div["met"])
        self.assertFalse(div["degraded"])
        self.assertTrue(div["can_pass_gate"])
        self.assertEqual(div["distinct_models"], 3)


if __name__ == "__main__":
    unittest.main()
