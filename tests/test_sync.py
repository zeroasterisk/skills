"""Tests for sync.py: exclusions, materialized plugins, managed-link checks, dry-run.

Hermetic: every test builds a tiny fake repo and a temporary HOME. The CLI is
exercised by running a copy of sync.py inside the fake repo (so REGISTRY_DIR is
the fake repo) with HOME pointing at the temp dir. Stdlib only, no network.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNC_PY = REPO_ROOT / "sync.py"


def load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_under_test", SYNC_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_skill(path: Path, name: str | None = None) -> None:
    name = name or path.name
    write(path / "SKILL.md", f"---\nname: {name}\ndescription: test skill {name}\n---\nbody\n")


def snapshot(*roots: Path) -> dict[str, tuple]:
    """Record every path (without following symlinks) with enough state to detect changes."""
    snap: dict[str, tuple] = {}
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for n in dirnames + filenames:
                p = Path(dirpath) / n
                st = p.lstat()
                target = os.readlink(p) if p.is_symlink() else None
                snap[str(p)] = (st.st_mode, st.st_ino, st.st_mtime_ns, st.st_size, target)
    return snap


class FakeEnv(unittest.TestCase):
    """Fake repo (plugins p1, p2 + plain source) and temp HOME."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.repo = self.tmp / "repo"
        self.home = self.tmp / "home"
        self.plugins_dir = self.home / ".gemini/config/plugins"
        self.skills_dir = self.home / ".gemini/config/skills"
        self.home.mkdir()
        self.repo.mkdir()
        shutil.copy(SYNC_PY, self.repo / "sync.py")

        write(
            self.repo / "registry.toml",
            """
[targets]
cloudcode_config = ""
local_catalog_dir = "~/.config/skills-sync"

[agents.jetski]
enabled = true
kind = "jetski"
tiers = ["zeroasterisk"]
skills_dir = "~/.gemini/config/skills"
plugins_dir = "~/.gemini/config/plugins"

[agents.cloudcode]
enabled = false

[[source]]
name = "fake/plugins"
tier = "zeroasterisk"
path = "plugins"

[[source]]
name = "fake/plain"
tier = "zeroasterisk"
path = "plain"
""",
        )
        p1 = self.repo / "plugins/p1"
        write(p1 / "plugin.json", "{}")
        write(p1 / "README.md", "p1")
        write(p1 / "hooks.json", "{}")
        write(p1 / "agents/x.md", "agent")
        make_skill(p1 / "skills/a")
        make_skill(p1 / "skills/b")
        p2 = self.repo / "plugins/p2"
        write(p2 / "plugin.json", "{}")
        make_skill(p2 / "skills/c")
        # Non-plugin source: a skill whose dir is named like a plugin, and a category dir.
        make_skill(self.repo / "plain/p1")
        make_skill(self.repo / "plain/cat/other")

    def set_local(self, **jetski_cfg: list[str]) -> None:
        lines = ["[agents.jetski]"]
        for k, v in jetski_cfg.items():
            lines.append(f"{k} = {v!r}".replace("'", '"'))
        write(self.home / ".config/skills-sync/local.toml", "\n".join(lines) + "\n")

    def run_sync(self, *args: str) -> str:
        env = dict(os.environ, HOME=str(self.home))
        proc = subprocess.run(
            [sys.executable, str(self.repo / "sync.py"), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr


class TierReportTest(FakeEnv):
    def jetski_count(self, out: str) -> int:
        line = next(l for l in out.splitlines() if l.strip().startswith("- jetski"))
        return int(line.split("->")[1].split()[0])

    def test_list_tiers_honors_excludes(self) -> None:
        self.assertEqual(self.jetski_count(self.run_sync("--list-tiers")), 5)
        self.set_local(exclude_skills=["a"])
        self.assertEqual(self.jetski_count(self.run_sync("--list-tiers")), 4)
        self.set_local(exclude_plugins=["p1"])
        # p1/a, p1/b excluded; plain "p1" skill is not a plugin and stays.
        self.assertEqual(self.jetski_count(self.run_sync("--list-tiers")), 3)

    def test_print_tier_report_passes_agent_cfg(self) -> None:
        sync = load_sync_module()
        source = {"name": "fake/plugins", "path": str(self.repo / "plugins"), "tier": "zeroasterisk"}
        sync.VERBOSE = False
        skills = sync.discover(source, {})
        self.assertEqual(len(skills), 3)
        import contextlib
        import io

        buf = io.StringIO()
        cfg = {"jetski": {"enabled": True, "tiers": ["zeroasterisk"], "exclude_skills": ["c"]}}
        with contextlib.redirect_stdout(buf):
            sync.print_tier_report(skills, cfg)
        self.assertIn("-> 2 skill(s)", buf.getvalue())


class MaterializedPluginTest(FakeEnv):
    def test_second_sync_is_noop(self) -> None:
        self.set_local(exclude_skills=["a"])
        first = self.run_sync()
        self.assertIn("linked plugin.json", first)
        p1 = self.plugins_dir / "p1"
        self.assertTrue(p1.is_dir() and not p1.is_symlink())
        self.assertTrue((p1 / "plugin.json").is_symlink())
        self.assertTrue((p1 / "skills/b").is_symlink())
        self.assertFalse((p1 / "skills/a").exists())
        self.assertTrue((self.plugins_dir / "p2").is_symlink())

        # Catalogs under ~/.config are rewritten every run; only compare the link dirs.
        before = snapshot(self.home / ".gemini")
        second = self.run_sync()
        self.assertNotIn(": linked ", second)
        self.assertNotIn("removed", second)
        self.assertEqual(before, snapshot(self.home / ".gemini"))

    def test_all_skills_excluded_skips_plugin(self) -> None:
        self.set_local(exclude_skills=["a"])
        self.run_sync()
        self.assertTrue((self.plugins_dir / "p1").is_dir())
        self.set_local(exclude_skills=["a", "b"])
        self.run_sync()
        self.assertFalse(os.path.lexists(self.plugins_dir / "p1"))
        self.assertTrue((self.plugins_dir / "p2").is_symlink())

    def test_restores_plain_symlink_when_exclusions_removed(self) -> None:
        self.set_local(exclude_skills=["a"])
        self.run_sync()
        self.set_local(exclude_skills=[])
        self.run_sync()
        self.assertTrue((self.plugins_dir / "p1").is_symlink())


class ManagedLinkTest(FakeEnv):
    def test_prefix_boundary(self) -> None:
        sync = load_sync_module()
        root = self.tmp / "managed"
        evil = self.tmp / "managed-evil"
        (root / "x").mkdir(parents=True)
        (evil / "x").mkdir(parents=True)
        links = self.tmp / "links"
        links.mkdir()
        (links / "good").symlink_to(root / "x")
        (links / "evil").symlink_to(evil / "x")
        sync.MANAGED_WORKSPACE_ROOTS[:] = [str(root)]
        self.assertTrue(sync.is_managed_link(links / "good"))
        self.assertFalse(sync.is_managed_link(links / "evil"))
        self.assertTrue(sync.is_managed_link(links / "evil", [str(evil)]))


class ExcludePluginsScopeTest(FakeEnv):
    def test_only_real_plugins_match(self) -> None:
        sync = load_sync_module()
        skills = []
        for src in ("plugins", "plain"):
            source = {"name": src, "path": str(self.repo / src), "tier": "zeroasterisk"}
            skills += sync.discover(source, {})
        cfg = {"exclude_plugins": ["p1", "cat"]}
        kept = {s["rel"] for s in sync.filter_skills_for_agent(skills, "jetski", ["zeroasterisk"], cfg)}
        self.assertEqual(kept, {"p2/skills/c", "p1", "cat/other"})
        by_rel = {s["rel"]: s for s in skills}
        self.assertEqual(sync.plugin_name_for_skill(by_rel["p1/skills/a"]), "p1")
        self.assertIsNone(sync.plugin_name_for_skill(by_rel["p1"]))
        self.assertIsNone(sync.plugin_name_for_skill(by_rel["cat/other"]))


class DryRunTest(FakeEnv):
    def test_fresh_dry_run_changes_nothing(self) -> None:
        self.set_local(exclude_skills=["a"])
        before = snapshot(self.tmp)
        out = self.run_sync("--dry-run")
        self.assertIn("[dry-run]", out)
        self.assertEqual(before, snapshot(self.tmp))
        self.assertFalse(self.plugins_dir.exists())

    def test_dry_run_with_symlinked_plugin_reports_without_walking(self) -> None:
        self.run_sync()  # p1 is now a plain dir symlink into the repo
        self.assertTrue((self.plugins_dir / "p1").is_symlink())
        self.set_local(exclude_skills=["a"])
        before = snapshot(self.tmp)
        out = self.run_sync("--dry-run")
        self.assertEqual(before, snapshot(self.tmp))
        self.assertIn("would replace symlink", out)
        self.assertIn(f"would symlink {self.plugins_dir / 'p1' / 'plugin.json'}", out)
        self.assertIn(f"would symlink {self.plugins_dir / 'p1' / 'skills' / 'b'}", out)
        self.assertNotIn(f"{self.plugins_dir / 'p1' / 'skills' / 'a'}", out)


class OverlapReportTest(FakeEnv):
    def test_detects_exact_and_normalized_overlaps_and_ignores_materialized_managed(self) -> None:
        import json

        # Add a second tier with an exact dup ("a") and normalized collision ("foo_bar" vs "foo-bar").
        team = self.tmp / "team"
        write(
            team / "a/SKILL.md",
            "---\nname: a\ndescription: team copy of a\nmetadata:\n  version: \"2.0.0\"\n---\nbody\n",
        )
        write(
            self.repo / "plain/foo-bar/SKILL.md",
            "---\nname: foo-bar\ndescription: oss copy\nmetadata:\n  version: \"1.3.0\"\n---\nbody\n",
        )
        write(
            team / "foo_bar/SKILL.md",
            "---\nname: foo_bar\ndescription: team copy\nmetadata:\n  version: \"1.1.0\"\n---\nbody\n",
        )
        write(
            self.home / ".config/skills-sync/local.toml",
            f"""
[agents.jetski]
tiers = ["zeroasterisk", "opm"]
exclude_skills = ["b"]

[[source]]
name = "fake/team"
tier = "opm"
path = "{team}"
""",
        )
        # Sync first so p1 is materialized (not plain symlink) — must NOT count as unmanaged drift.
        self.run_sync()

        # Add one unmanaged plugin skill and one unmanaged standalone disabled skill.
        write(
            self.plugins_dir / "ext-plugin/skills/ext-one/SKILL.md",
            "---\nname: ext-one\ndescription: external skill\n---\nbody\n",
        )
        write(
            self.skills_dir / "local-off/SKILL.md",
            "---\nname: local-off\ndescription: disabled local skill\ndisable-model-invocation: true\n---\nbody\n",
        )

        before = snapshot(self.home)
        raw_json = self.run_sync("--overlaps", "--json")
        self.assertEqual(before, snapshot(self.home))

        data = json.loads(raw_json)
        self.assertEqual(data["summary"]["unmanaged_skills"], 2)
        self.assertEqual(data["summary"]["overlap_groups"], 2)

        by_norm = {ov["norm_name"]: ov for ov in data["overlaps"]}
        self.assertEqual(by_norm["a"]["kind"], "exact")
        self.assertEqual(by_norm["foo-bar"]["kind"], "normalized")
        versions = {c["tier"]: c["version"] for c in by_norm["foo-bar"]["copies"]}
        self.assertEqual(versions, {"zeroasterisk": "1.3.0", "opm": "1.1.0"})

        buckets = {b["bucket"]: b for b in data["unmanaged_buckets"]}
        self.assertIn("plugin:ext-plugin", buckets)
        self.assertIn("local:standalone", buckets)
        self.assertEqual(buckets["local:standalone"]["disabled_count"], 1)

        text_out = self.run_sync("--overlaps")
        self.assertIn("Cross-Tier Overlap & Drift Summary", text_out)
        self.assertIn("foo-bar [normalized]", text_out)
        self.assertIn("plugin:ext-plugin", text_out)

    def test_observe_only_transitive_disabled_and_triage_policies(self) -> None:
        import json

        # Create an external observe-only plugin with a bundled skill + transitive skills.json,
        # plus a disabled plugin and an archived external skill directory.
        depot = self.tmp / "fake-depot/repo"
        write(
            depot / "shared/humanizer/SKILL.md",
            "---\nname: humanizer\ndescription: shared v4\nmetadata:\n  version: \"4.0.0\"\n---\n",
        )
        write(
            self.repo / "plugins/p2/skills/humanizer/SKILL.md",
            "---\nname: humanizer\ndescription: oss v2\nmetadata:\n  version: \"2.0.0\"\n---\n",
        )
        write(
            self.repo / "plugins/p2/skills/inactive-one/SKILL.md",
            "---\nname: inactive-one\ndescription: inactive\ndisable-model-invocation: true\n---\n",
        )
        # External plugin installed directly into plugins_dir (not managed by sync.py).
        ext_plug = self.plugins_dir / "ext-bundle"
        write(ext_plug / "plugin.json", json.dumps({"name": "ext-bundle"}))
        write(
            ext_plug / "skills/a/SKILL.md",
            "---\nname: a\ndescription: ext copy of a (older)\nmetadata:\n  version: \"1.0.0\"\n---\n",
        )
        write(
            ext_plug / "skills.json",
            json.dumps({"entries": [{"path": "repo/shared/humanizer"}]}),
        )
        # Bump OSS copy of `a` to 2.0.0 so we test STALE_WINNER warning when ext-bundle wins.
        write(
            self.repo / "plugins/p1/skills/a/SKILL.md",
            "---\nname: a\ndescription: oss copy of a (newer)\nmetadata:\n  version: \"2.0.0\"\n---\n",
        )
        # Disabled plugin in plugins_dir.
        dis_plug = self.plugins_dir / "off-plug"
        write(dis_plug / "plugin.json", json.dumps({"name": "off-plug"}))
        write(dis_plug / "skills/off-skill/SKILL.md", "---\nname: off-skill\ndescription: off\n---\n")
        # Archived external source (not linked into plugins_dir/skills_dir).
        archived = self.tmp / "ext-archived/skills/old-tool"
        write(archived / "SKILL.md", "---\nname: old-tool\ndescription: archived\n---\n")

        write(
            self.home / ".config/skills-sync/local.toml",
            f"""
[agents.jetski]
tiers = ["zeroasterisk"]
exclude_skills = ["a", "humanizer"]
disabled_plugins = ["off-plug"]

[agents.jetski.path_prefixes]
repo = "{depot}"

[skill.inactive-one]
active = false

[[source]]
name = "work/ext-bundle"
tier = "work"
path = "{ext_plug}"
sync = false

[[source]]
name = "ext/off-plug"
tier = "external"
path = "{dis_plug}"
sync = false

[[source]]
name = "ext/archived"
tier = "external"
path = "{self.tmp / 'ext-archived/skills'}"
sync = false

[overlaps.humanizer]
strategy = "overlay"
winner = "shared"
note = "shared v4 wins in jetski"

[overlaps.a]
strategy = "overlay"
winner = "work/ext-bundle"
note = "intentional stale-winner check"

[overlaps.semantic-pair]
strategy = "keep-all"
members = ["b", "c"]
note = "both stay active"
""",
        )

        # Running sync must NOT symlink observe-only sources or touch ext-bundle.
        self.run_sync()
        self.assertFalse((self.skills_dir / "old-tool").exists())
        self.assertTrue((ext_plug / "plugin.json").is_file())
        # Public ai-catalog.json must not include observe-only skills.
        pub_cat = json.loads((self.repo / "ai-catalog.json").read_text(encoding="utf-8"))
        pub_names = {e["displayName"] for e in pub_cat["entries"]}
        self.assertNotIn("old-tool", pub_names)
        self.assertNotIn("off-skill", pub_names)

        # --list-tiers should show observed count and NOT add observe-only to synced subscription count.
        lt = self.run_sync("--list-tiers")
        self.assertIn("observed=", lt)
        self.assertEqual(
            int(next(l for l in lt.splitlines() if l.strip().startswith("- jetski")).split("->")[1].split()[0]),
            4,  # b, c, plain/p1, plain/cat/other (a, humanizer excluded; inactive-one inactive)
        )

        # --overlaps --json checks.
        data = json.loads(self.run_sync("--overlaps", "--json"))
        self.assertEqual(data["summary"]["unmanaged_skills"], 0)
        by_norm = {ov["norm_name"]: ov for ov in data["overlaps"]}
        self.assertEqual(by_norm["humanizer"]["triage"], "TRIAGED:overlay")
        self.assertEqual(by_norm["a"]["triage"], "WARN:overlay")
        self.assertTrue(any("stale winner" in w for w in by_norm["a"]["warnings"]))
        self.assertEqual(by_norm["semantic-pair"]["kind"], "semantic")
        self.assertEqual(by_norm["semantic-pair"]["triage"], "TRIAGED:keep-all")

        # Verify disabled plugin & archived statuses via agent summary.
        j = data["summary"]["agents"]["jetski"]
        self.assertGreaterEqual(j["disabled_skills"], 1)
        self.assertEqual(j["archived_skills"], 1)
        self.assertEqual(j["active_transitive_skills"], 1)


class DoctorTest(FakeEnv):
    """Hermetic tests for --doctor safety, expiry, MCP manifests/probes, and token budgets."""

    def run_sync_raw(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run(
            [sys.executable, str(self.repo / "sync.py"), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_doctor_is_read_only_and_clean_json(self) -> None:
        import json

        self.run_sync()
        before_home = snapshot(self.home)
        before_repo = snapshot(self.repo)

        proc = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("[sync]", proc.stdout)
        data = json.loads(proc.stdout)
        self.assertTrue(data["summary"]["ok"])
        self.assertEqual(data["summary"]["errors"], 0)
        self.assertEqual(data["summary"]["warnings"], 0)

        text_proc = self.run_sync_raw("--doctor")
        self.assertEqual(text_proc.returncode, 0, text_proc.stdout + text_proc.stderr)
        self.assertIn("[OK]", text_proc.stdout)
        self.assertEqual(before_home, snapshot(self.home))
        self.assertEqual(before_repo, snapshot(self.repo))

    def test_rejects_unsafe_identifiers_and_traversal(self) -> None:
        import json

        sync = load_sync_module()
        for good in ("alan-writing-style", "foo_bar", "Google.pkg.v1", "a:b@1+2"):
            self.assertIsNone(sync.validate_identifier(good), good)
        for bad in ("", ".", "..", "a/b", "../x", "x\\y", "a b", "a;rm", "a$HOME", "a`id`", "a'b", 'a"b', "a|b", "a&b"):
            self.assertIsNotNone(sync.validate_identifier(bad), bad)
        for bad_path in ("", "/abs", "skills/.", "skills/..", "a/b/..", "a//b", "a/b;c"):
            self.assertIsNotNone(sync.validate_identifier(bad_path, allow_slash=True), bad_path)
        self.assertIsNone(sync.validate_identifier("repo/shared/humanizer", allow_slash=True))

        # Wire an unsafe skills.json traversal path and an unsafe MCP server key and skill frontmatter name.
        bad_plug = self.plugins_dir / "bad-plug"
        write(bad_plug / "plugin.json", json.dumps({"name": "bad-plug"}))
        write(bad_plug / "skills.json", json.dumps({"entries": [{"path": "repo/../secret"}]}))
        write(bad_plug / "mcp_config.json", json.dumps({"mcpServers": {"bad;name": {"command": sys.executable}}}))
        write(self.skills_dir / "evil-fm/SKILL.md", "---\nname: ../escape\ndescription: x\n---\n")

        proc = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        targets = {(f["check"], f["severity"], f["target"]) for f in data["findings"]}
        self.assertIn(("path_safety", "error", "jetski:plugins/bad-plug/skills.json"), targets)
        self.assertIn(("path_safety", "error", "jetski:mcp:bad-plug:bad;name"), targets)
        self.assertIn(("path_safety", "error", "jetski:skills/evil-fm:name"), targets)

    def test_review_after_expiry_and_validation(self) -> None:
        import json

        write(
            self.repo / "plain/meta-due/SKILL.md",
            '---\nname: meta-due\ndescription: d\nmetadata:\n  review_after: "2020-05-01"\n---\n',
        )
        write(
            self.home / ".config/skills-sync/local.toml",
            """
[skill.a]
review_after = "2020-01-01"
note = "legacy trial"

[skill.b]
review_after = 2099-12-31
note = "far future"
""",
        )
        proc = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        rows = {r["name"]: r for r in data["review_after"]}
        self.assertEqual(rows["a"]["status"], "expired")
        self.assertEqual(rows["meta-due"]["status"], "expired")
        self.assertEqual(rows["b"]["status"], "ok")
        self.assertEqual(data["summary"]["warnings"], 2)

        # Malformed review_after must be an error (exit 1).
        write(
            self.home / ".config/skills-sync/local.toml",
            '[skill.a]\nreview_after = "not-a-date"\n',
        )
        bad = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(bad.returncode, 1)
        bad_data = json.loads(bad.stdout)
        self.assertTrue(any(f["check"] == "review_after" and f["severity"] == "error" for f in bad_data["findings"]))

    def test_mcp_manifest_mismatch_symlink_and_drift(self) -> None:
        import json

        self.run_sync()
        # 1. Plugin with only mcp.json -> mismatch warning.
        only_alt = self.plugins_dir / "only-alt"
        write(only_alt / "plugin.json", "{}")
        write(only_alt / "mcp.json", json.dumps({"mcpServers": {"s1": {"command": sys.executable}}}))

        # 2. Plugin with mcp_config.json symlinked to mcp.json -> ok, no warning, no double-count.
        linked = self.plugins_dir / "linked-ok"
        write(linked / "plugin.json", "{}")
        write(linked / "mcp.json", json.dumps({"mcpServers": {"s2": {"command": sys.executable}}}))
        (linked / "mcp_config.json").symlink_to("mcp.json")

        # 3. Plugin with differing mcp.json and mcp_config.json -> drift warning.
        drifted = self.plugins_dir / "drifted"
        write(drifted / "plugin.json", "{}")
        write(drifted / "mcp.json", json.dumps({"mcpServers": {"s3": {"command": sys.executable, "args": ["-V"]}}}))
        write(drifted / "mcp_config.json", json.dumps({"mcpServers": {"s3": {"command": sys.executable}}}))

        # 4. Disabled plugin with only mcp.json -> ignored.
        off = self.plugins_dir / "off-plug"
        write(off / "plugin.json", json.dumps({"disabled": True}))
        write(off / "mcp.json", json.dumps({"mcpServers": {"s4": {"command": sys.executable}}}))

        proc = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        warns = [(f["target"], f["message"]) for f in data["findings"] if f["severity"] == "warn"]
        self.assertTrue(any(t == "jetski:only-alt" and "mismatch" in m for t, m in warns), warns)
        self.assertTrue(any(t == "jetski:drifted" and "drift" in m for t, m in warns), warns)
        self.assertFalse(any(t == "jetski:linked-ok" for t, _ in warns), warns)
        self.assertFalse(any(t == "jetski:off-plug" for t, _ in warns), warns)

        server_ids = [s["id"] for s in data["agents"]["jetski"]["mcp_servers"]]
        self.assertEqual(server_ids.count("linked-ok:s2"), 1)
        self.assertNotIn("only-alt:s1", server_ids)

        # 5. Broken symlink and invalid JSON -> exit 1 errors.
        broken = self.plugins_dir / "broken-mcp"
        write(broken / "plugin.json", "{}")
        (broken / "mcp_config.json").symlink_to("missing.json")
        bad_json = self.plugins_dir / "bad-json"
        write(bad_json / "plugin.json", "{}")
        write(bad_json / "mcp_config.json", "{not json")
        err_proc = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(err_proc.returncode, 1)

    def test_token_budget_includes_mcp_schemas_and_rules(self) -> None:
        import json

        self.run_sync()
        # Add always-on rule, plugin rule, scoped GEMINI.md, global MCP server + cached schemas,
        # plus an unmatched schema cache dir that must NOT be counted in configured totals.
        write(self.home / ".gemini/config/rules/global.md", "r" * 400)  # 100 tok
        write(self.home / ".gemini/config/plugins/p1/GEMINI.md", "g" * 800)  # 200 tok scoped
        write(
            self.home / ".gemini/config/mcp_config.json",
            json.dumps({"mcpServers": {"demo": {"serverUrl": "https://mcp.example.com"}}}),
        )
        schema_dir = self.home / ".gemini/mcp-cache"
        write(schema_dir / "demo/tool_a.json", "x" * 1000)
        write(schema_dir / "demo/tool_b.json", "x" * 600)  # 1600 bytes = 400 tok
        write(schema_dir / "orphan/unused.json", "z" * 4000)
        write(
            self.home / ".config/skills-sync/local.toml",
            f"""
[agents.jetski]
mcp_schema_dir = "{schema_dir}"

[doctor.budget.jetski]
warn_tokens = 300
warn_always_on_tokens = 50
""",
        )
        proc = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        tok = data["agents"]["jetski"]["tokens"]
        self.assertEqual(tok["rules_tokens"], 100)
        self.assertEqual(tok["scoped_rules_tokens"], 200)
        self.assertEqual(tok["mcp_schema_tokens"], 400)
        self.assertEqual(tok["mcp_tool_count"], 2)
        self.assertGreater(tok["skills_tokens"], 0)
        self.assertEqual(tok["always_on_tokens"], tok["skills_tokens"] + 100)
        self.assertEqual(tok["total_with_mcp_schemas_tokens"], tok["always_on_tokens"] + 400)
        self.assertEqual(tok["unmatched_schema_cache_dirs"], ["orphan"])
        budget_warns = [f for f in data["findings"] if f["check"] == "token_budget"]
        self.assertEqual(len(budget_warns), 2)

    def test_mcp_probe_approval_framing_timeout_and_secrets(self) -> None:
        import json
        import time as _time

        self.run_sync()
        sentinel = self.tmp / "unapproved-ran"
        secret_env = "SUPER_SECRET_ENV_VALUE_999"
        secret_hdr = "Bearer SUPER_SECRET_HDR_888"

        plug = self.plugins_dir / "mcp-plug"
        write(plug / "plugin.json", "{}")
        scripts = plug / "bin"
        write(
            scripts / "good.py",
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "  msg = json.loads(line)\n"
            "  if msg.get('id') == 1:\n"
            "    print(json.dumps({'jsonrpc':'2.0','id':1,'result':{'protocolVersion':'2024-11-05','capabilities':{}}}), flush=True)\n"
            "  elif msg.get('id') == 2:\n"
            "    print(json.dumps({'jsonrpc':'2.0','id':2,'result':{'tools':[{'name':'ping','description':'ok'}]}}), flush=True)\n",
        )
        write(
            scripts / "noisy.py",
            "import sys; print('serving banner on stdout!', flush=True); sys.stdin.read()\n",
        )
        write(
            scripts / "hang.py",
            "import time; time.sleep(30)\n",
        )
        write(
            scripts / "unapproved.py",
            f"from pathlib import Path; Path({str(sentinel)!r}).write_text('ran')\n",
        )
        write(
            plug / "mcp_config.json",
            json.dumps({
                "mcpServers": {
                    "good": {"command": sys.executable, "args": ["${PLUGIN_ROOT}/bin/good.py"], "env": {"API_KEY": secret_env}},
                    "noisy": {"command": sys.executable, "args": ["${PLUGIN_ROOT}/bin/noisy.py"]},
                    "hang": {"command": sys.executable, "args": ["${PLUGIN_ROOT}/bin/hang.py"]},
                    "unapproved": {"command": sys.executable, "args": ["${PLUGIN_ROOT}/bin/unapproved.py"]},
                    "remote": {"serverUrl": "https://mcp.example.com", "headers": {"Authorization": secret_hdr}},
                }
            }),
        )
        write(
            self.home / ".config/skills-sync/local.toml",
            """
[doctor]
approved_mcp_servers = ["mcp-plug:good", "mcp-plug:noisy", "mcp-plug:hang"]
""",
        )

        # Without --probe-mcp: nothing spawns, exit 0, no secrets leaked.
        no_probe = self.run_sync_raw("--doctor", "--json")
        self.assertEqual(no_probe.returncode, 0, no_probe.stdout + no_probe.stderr)
        self.assertFalse(sentinel.exists())
        self.assertNotIn(secret_env, no_probe.stdout + no_probe.stderr)
        self.assertNotIn(secret_hdr, no_probe.stdout + no_probe.stderr)

        # Single approved good server probe -> exit 0, ok, and captures live tools/list schema bytes.
        good_proc = self.run_sync_raw("--doctor", "--json", "--probe-mcp", "mcp-plug:good")
        self.assertEqual(good_proc.returncode, 0, good_proc.stdout + good_proc.stderr)
        self.assertFalse(sentinel.exists())
        self.assertNotIn(secret_env, good_proc.stdout)
        self.assertNotIn(secret_hdr, good_proc.stdout)
        good_data = json.loads(good_proc.stdout)
        srvs = {s["id"]: s for s in good_data["agents"]["jetski"]["mcp_servers"]}
        self.assertEqual(srvs["mcp-plug:good"]["probe"], "ok")
        self.assertEqual(srvs["mcp-plug:unapproved"]["probe"], "skipped (not selected)")
        self.assertEqual(good_data["agents"]["jetski"]["tokens"]["mcp_tool_count"], 1)
        self.assertGreater(good_data["agents"]["jetski"]["tokens"]["mcp_schema_tokens"], 0)

        # Full --probe-mcp with short timeout -> refuses unapproved without spawning, catches noisy framing & timeout quickly.
        t0 = _time.monotonic()
        all_proc = self.run_sync_raw("--doctor", "--json", "--probe-mcp", "--mcp-timeout", "0.4")
        elapsed = _time.monotonic() - t0
        self.assertEqual(all_proc.returncode, 1)
        self.assertLess(elapsed, 5.0)
        self.assertFalse(sentinel.exists(), "unapproved MCP server must NEVER be spawned")
        all_data = json.loads(all_proc.stdout)
        all_srvs = {s["id"]: s for s in all_data["agents"]["jetski"]["mcp_servers"]}
        self.assertEqual(all_srvs["mcp-plug:good"]["probe"], "ok")
        self.assertEqual(all_srvs["mcp-plug:noisy"]["probe"], "fail_framing")
        self.assertEqual(all_srvs["mcp-plug:hang"]["probe"], "fail_timeout")
        self.assertEqual(all_srvs["mcp-plug:unapproved"]["probe"], "refused_unapproved")
        self.assertEqual(all_data["summary"]["mcp_refused"], 1)

        # Unknown server ID -> error.
        unk = self.run_sync_raw("--doctor", "--probe-mcp", "mcp-plug:does-not-exist")
        self.assertEqual(unk.returncode, 1)


if __name__ == "__main__":
    unittest.main()
