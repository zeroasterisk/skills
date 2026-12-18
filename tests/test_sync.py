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


if __name__ == "__main__":
    unittest.main()
