# Jetski Harness Recipes for `council`

Concrete execution templates for running isolated 3-delegate council rounds inside Jetski / Antigravity, with named multi-model presets, cross-family diversity guardrails, and parallel distinct-model fallbacks in `~/.config/council/roster.json`.

---

## 1. Subagent Registration and Multi-Model Roster

### A. Default Seats (built-in `research` subagent)

Without a roster, the template runs three seats on the built-in read-only `research` subagent on the `pro` tier. The plugin ships no agent file, so it does not depend on any single harness's agent frontmatter.

### B. Multi-Model Roster (`~/.config/council/roster.json`)

Request-time `model` values in `invoke_subagent` and `run_workflow` accept tier names (`inherit`, `flash_lite`, `flash`, `pro`), not raw model IDs. Documented Markdown agent frontmatter also takes tiers only. For three distinct models, define one read-only custom agent per seat using whatever per-agent model pinning your harness supports, and group them into presets in `~/.config/council/roster.json`.

Each seat is a custom agent in `.agents/agents/` or `~/.gemini/config/agents/`:
* **Markdown agent** (`<type_name>.md` or `<type_name>/agent.md`): its `tools` list must contain only read-only tools (`read_file`, legacy `view_file`, `grep_search`) with no `mcpServers`, `skills`, or `plugins`.
* **Declarative JSON agent** (`<type_name>/agent.json`): its `mixinConfig.tools` list must be non-empty with zero write, shell, browser, or spawn tools, and `customizationDiscovery.mcp.inheritUser` must be `false`.

The template vets every seat before launching and replaces any unverified seat with `research`, unless the roster sets `"allow_unverified": true` (labeled `tools unverified`).

#### Example v2 `~/.config/council/roster.json` (kept outside public git repos)

Legacy v1 flat rosters (`seats` + optional singular `fallback`) still work. Prefer v2 `presets` when you want quick switching between balanced, heavy, fast, and single-family councils:

```json
{
  "version": 2,
  "default_preset": "balanced",
  "presets": {
    "balanced": {
      "aliases": ["default", "standard"],
      "description": "Strong cross-family default (2 external + 1 primary).",
      "seats": [
        {"label": "<Primary High>", "type_name": "council-p1-high", "family": "primary", "quota_bucket": "bucket-p1"},
        {"label": "<External A High>", "type_name": "council-ext-a-high", "family": "external", "quota_bucket": "bucket-ext"},
        {"label": "<External B Medium>", "type_name": "council-ext-b-med", "family": "external", "quota_bucket": "bucket-ext"}
      ],
      "fallbacks": [
        {"label": "<Primary Alt>", "type_name": "council-p2-high", "family": "primary", "quota_bucket": "bucket-p2"}
      ],
      "policy": {
        "min_distinct_models": 3,
        "min_distinct_families": 2,
        "primary_family": "primary",
        "min_external_seats": 1,
        "max_same_model": 1,
        "allow_degraded_pass": false
      }
    },
    "heavy": {
      "aliases": ["deep", "big", "max", "beefy"],
      "description": "Largest reasoning models for high-stakes reviews.",
      "seats": [
        {"label": "<Primary XHigh>", "type_name": "council-p1-xhigh", "family": "primary", "quota_bucket": "bucket-p1"},
        {"label": "<External A Max>", "type_name": "council-ext-a-max", "family": "external", "quota_bucket": "bucket-ext"},
        {"label": "<External B Max>", "type_name": "council-ext-b-max", "family": "external", "quota_bucket": "bucket-ext"}
      ],
      "fallbacks": [
        {"label": "<Primary Alt>", "type_name": "council-p2-high", "family": "primary", "quota_bucket": "bucket-p2"}
      ],
      "policy": {
        "min_distinct_models": 3,
        "min_distinct_families": 2,
        "primary_family": "primary",
        "min_external_seats": 1,
        "max_same_model": 1,
        "allow_degraded_pass": false
      }
    },
    "fast": {
      "aliases": ["light", "small", "quick", "cheap"],
      "description": "Clean session histories across lighter or lower-effort models.",
      "seats": [
        {"label": "<Primary Fast>", "type_name": "council-p1-fast", "family": "primary", "quota_bucket": "bucket-p-fast"},
        {"label": "<External A Low>", "type_name": "council-ext-a-low", "family": "external", "quota_bucket": "bucket-ext"},
        {"label": "<External B Low>", "type_name": "council-ext-b-low", "family": "external", "quota_bucket": "bucket-ext"}
      ],
      "fallbacks": [
        {"label": "<Primary Low>", "type_name": "council-p1-low", "family": "primary", "quota_bucket": "bucket-p1"}
      ],
      "policy": {
        "min_distinct_models": 3,
        "min_distinct_families": 2,
        "primary_family": "primary",
        "min_external_seats": 1,
        "max_same_model": 1,
        "allow_degraded_pass": false
      }
    }
  }
}
```

Custom agents are discovered when a conversation starts. Start a new conversation after adding a new agent definition.

---

## 2. Primary Execution Path: `run_workflow` Parallel Fan-Out

When `run_workflow` is available, prefer it over manual subagent calls:
* Every delegate runs as an isolated, single-use cold-start trajectory (`agent()`).
* `parallel(items, fn)` cancels sibling tasks when one raises, so `run_seat` catches exceptions per seat.
* Preset lookup supports exact names and case-insensitive aliases (`heavy` / `deep`, `fast` / `light`, etc.) and stays backward-compatible with v1 flat rosters.
* Fallback selection picks **distinct** healthy replacement models (preferring the failed seat's `family` first, skipping exhausted `quota_bucket`s on `Individual quota reached` errors, respecting `max_same_model`), and executes all needed fallbacks **in parallel**.
* If diversity cannot meet `policy` (and `allow_degraded` is `false`), the script skips wasted fallback calls, extracts quota reset times (`Resets in ...`), and returns `diversity.can_pass_gate = false` so the orchestrator stops instead of rubber-stamping a single-model round.
* Ordering `findings` *before* `score` in the `finish` JSON Schema enforces findings-first adversarial grading.

### Preparing the Context Snapshot

Write any diff, RFC/design draft, or problem statement to `<appDataDir>/brain/<conversation-id>/scratch/council-round-<N>-context.md`, **never** inside the repository working tree. Keep the snapshot strictly factual:
* User request / ticket goal
* Target files or full current draft / diff
* Exact test/lint/typecheck/link checks already run and their pass/fail output
* **Omit** author justifications, prior round scores, prior delegate arguments, and the target score bar (such as `9/10` or `9.5/10`).

### `run_workflow` Script Template

Call `run_workflow` with `Description="Council review (Round <N>)"` and `Args={"context_path": "<abs-path-to-context-md>", "is_scored_review": true, "round": 1, "preset": "balanced", "allow_degraded": false}` (omit `preset` to use `default_preset`):

```python
import json
import re
from pathlib import Path

ctx_path = args["context_path"]
is_review = bool(args.get("is_scored_review", True))
round_num = int(args.get("round", 1))
requested_preset = args.get("preset")
allow_degraded = bool(args.get("allow_degraded", False))
policy_override = args.get("policy") or {}

READ_ONLY_TOOLS = {"read_file", "view_file", "grep_search"}
WRITE_OR_SPAWN_TOOLS = {
    "run_command", "bash", "shell", "write_file", "write_to_file", "edit_file",
    "delete_file", "replace_file_content", "multi_replace_file_content",
    "multi_edit", "invoke_subagent", "define_subagent", "run_workflow",
    "swarm", "call_mcp_tool", "browser_subagent", "schedule",
}
AGENT_DIRS = [Path.cwd() / ".agents" / "agents", Path.home() / ".gemini" / "config" / "agents"]

DEFAULT_SEATS = [
    {"label": "Delegate 1 (pro)", "type_name": "research", "model": "pro"},
    {"label": "Delegate 2 (pro)", "type_name": "research", "model": "pro"},
    {"label": "Delegate 3 (pro)", "type_name": "research", "model": "pro"},
]
DEFAULT_POLICY = {
    "min_distinct_models": 1,
    "min_distinct_families": 1,
    "primary_family": None,
    "min_external_seats": 0,
    "max_same_model": 3,
    "allow_degraded_pass": False,
}


def seat_model_key(seat):
    """Best-effort canonical identifier used to enforce distinct models per round."""
    return str(
        seat.get("model_id")
        or seat.get("plan_model")
        or seat.get("tier")
        or seat.get("model")
        or seat["type_name"]
    )


def normalize_fallbacks(obj):
    """Return ordered fallback list from `fallbacks` or legacy singular `fallback`."""
    if not isinstance(obj, dict):
        return []
    if obj.get("fallbacks"):
        return list(obj["fallbacks"])
    if obj.get("fallback"):
        return [obj["fallback"]]
    return []


def resolve_roster(roster, preset_name=None, explicit_seats=None, extra_policy=None):
    """Resolve (preset_key, seats, pool_fallbacks, policy) from a v1 or v2 roster dict."""
    base_policy = dict(DEFAULT_POLICY)
    if isinstance(roster, dict) and isinstance(roster.get("policy"), dict):
        base_policy.update(roster["policy"])
    if explicit_seats:
        if extra_policy:
            base_policy.update(extra_policy)
        return ("custom", list(explicit_seats), [], base_policy)
    if not roster:
        if preset_name:
            raise ValueError(f"Preset {preset_name!r} requested, but no roster.json was found.")
        if extra_policy:
            base_policy.update(extra_policy)
        return ("default-research", [dict(s) for s in DEFAULT_SEATS], [], base_policy)

    presets = roster.get("presets")
    if isinstance(presets, dict) and presets:
        target = (preset_name or roster.get("default_preset") or "balanced").strip().lower()
        chosen_key, chosen = None, None
        for key, cfg in presets.items():
            aliases = [str(a).strip().lower() for a in (cfg.get("aliases") or [])]
            if key.strip().lower() == target or target in aliases:
                chosen_key, chosen = key, cfg
                break
        if chosen is None:
            names = ", ".join(sorted(presets))
            raise ValueError(f"Unknown council preset {preset_name!r}. Available presets: {names}")
        has_preset_fb = "fallbacks" in chosen or "fallback" in chosen
        pool_fb = normalize_fallbacks(chosen) if has_preset_fb else normalize_fallbacks(roster)
        policy = {**base_policy, "max_same_model": 1}
        if isinstance(chosen.get("policy"), dict):
            policy.update(chosen["policy"])
        if extra_policy:
            policy.update(extra_policy)
        return (chosen_key, list(chosen["seats"]), pool_fb, policy)

    if preset_name:
        raise ValueError(
            f"Preset {preset_name!r} requested, but roster.json uses the flat v1 schema with no presets."
        )
    if extra_policy:
        base_policy.update(extra_policy)
    return ("default", list(roster["seats"]), normalize_fallbacks(roster), base_policy)


def is_bucket_quota_exhausted(err_text):
    """True when an error signals shared account/bucket quota exhaustion (not a 0s blip)."""
    return bool(re.search(r"individual quota reached", str(err_text), re.I))


def extract_quota_reset(err_text):
    """Extract a 'Resets in ...' hint from a 429/RESOURCE_EXHAUSTED error, or None."""
    m = re.search(r"Resets in ([0-9a-zA-Z]+)", str(err_text))
    return m.group(1) if m else None


def read_agent(seat):
    """`tools`, `model`, and extra capability keys from the seat's agent file, or None if unreadable."""
    name = seat["type_name"]
    for j in [d / name / "agent.json" for d in AGENT_DIRS]:
        if not j.is_file():
            continue
        try:
            cfg = json.loads(j.read_text(encoding="utf-8"))
            ac = (cfg.get("config") or {}).get("agentConfig") or {}
            t_objs = ((ac.get("mixinConfig") or {}).get("tools")) or []
            tools = [str(t.get("name") or "") for t in t_objs if isinstance(t, dict)]
            disc = ac.get("customizationDiscovery") or {}
            extras = ["mcp"] if (disc.get("mcp") or {}).get("inheritUser", True) else []
            pmodel = ((ac.get("cascadeConfig") or {}).get("plannerConfig") or {}).get("planModel")
        except Exception:
            return None
        if not tools or any(t in WRITE_OR_SPAWN_TOOLS or not t for t in tools):
            return {"tools": ["run_command"], "model": None, "extras": extras}
        return {"tools": ["read_file"], "model": pmodel or "pinned", "extras": extras}
    for f in [p for d in AGENT_DIRS for p in (d / f"{name}.md", d / name / "agent.md")]:
        if not f.is_file():
            continue
        m = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(\n|$)", f.read_text(encoding="utf-8"), re.DOTALL)
        if not m:
            return None
        tools, model, extras, in_tools = [], None, [], False
        for line in m.group(1).splitlines():
            line = re.sub(r"(^|\s+)#.*$", "", line)
            if not line.strip():
                continue
            if not line.startswith((" ", "\t", "-")):  # a new top-level key ends the tools block
                key, _, value = line.partition(":")
                key, value = key.strip(), value.strip()
                in_tools = key == "tools"
                if key == "model":
                    model = value.strip("'\"") or None
                if key in ("mcpServers", "skills", "plugins") and value not in ("[]", "{}"):
                    extras.append(key)
                if in_tools and value.strip().startswith("["):
                    if not value.strip().endswith("]"):
                        return None  # a flow list that wraps lines is not parsed here
                    tools += [t.strip().strip("'\"") for t in value.strip().strip("[]").split(",") if t.strip()]
                    in_tools = False
            elif in_tools:
                item = line.strip()
                if not item.startswith("- ") or not item[2:].strip():
                    return None  # a tools entry this parser does not understand
                tools.append(item[2:].strip().strip("'\""))
        return {"tools": tools, "model": model, "extras": extras}
    return None


def vet(seat):
    """Keep a seat only if its tools are verifiably read-only; otherwise use `research`."""
    nested_fb = [vet(fb) for fb in normalize_fallbacks(seat)]
    base = {k: v for k, v in seat.items() if k not in ("fallback", "fallbacks")}
    if nested_fb:
        base["fallbacks"] = nested_fb
    research = {
        **base,
        "label": f"{seat['label']}; substituted research",
        "type_name": "research",
        "model": "pro",
    }
    if seat["type_name"] == "research":
        return base
    if seat["type_name"] in ("self", "browser"):
        log(f"{seat['type_name']}: built-in with write or browser tools; using research")
        return research
    agent_file = read_agent(seat)
    if agent_file is None:
        if seat.get("allow_unverified"):
            log(f"{seat['type_name']}: tools unverified; running because the roster allows it")
            return {**base, "label": f"{seat['label']}, tools unverified"}
        log(f"{seat['type_name']}: no readable agent file; using research")
        return research
    tools = agent_file["tools"]
    if not tools or not set(tools) <= READ_ONLY_TOOLS or agent_file["extras"]:
        log(f"{seat['type_name']}: tools {tools}, extras {agent_file['extras']} are not read-only; using research")
        return research
    return {**base, "tier": agent_file["model"] or "inherit"}


def evaluate_diversity(succeeded_seats, total_seats, policy, fallback_count=0, quota_resets=None):
    """Evaluate model/family diversity against policy; degraded rounds never auto-pass."""
    model_counts = {}
    families = set()
    primary_family = policy.get("primary_family")
    external_seats = 0
    for s in succeeded_seats:
        mk = seat_model_key(s)
        model_counts[mk] = model_counts.get(mk, 0) + 1
        fam = s.get("family")
        if fam:
            families.add(fam)
            if primary_family and fam != primary_family:
                external_seats += 1

    reasons = []
    if len(succeeded_seats) < total_seats:
        reasons.append(f"only {len(succeeded_seats)}/{total_seats} seats succeeded")
    min_models = int(policy.get("min_distinct_models", 1))
    if len(model_counts) < min_models:
        reasons.append(f"distinct models {len(model_counts)} < {min_models}")
    min_families = int(policy.get("min_distinct_families", 1))
    if min_families > 1 and len(families) < min_families:
        reasons.append(f"distinct families {len(families)} < {min_families}")
    min_ext = int(policy.get("min_external_seats", 0))
    if primary_family and min_ext > 0 and external_seats < min_ext:
        reasons.append(f"non-{primary_family} seats {external_seats} < {min_ext}")
    max_same = int(policy.get("max_same_model", total_seats))
    dups = {m: c for m, c in model_counts.items() if c > max_same}
    if dups:
        reasons.append(f"model count exceeded max_same_model={max_same}: {dups}")

    met = len(reasons) == 0
    degraded = not met
    can_pass = met or bool(policy.get("allow_degraded_pass", False))
    return {
        "met": met,
        "degraded": degraded,
        "can_pass_gate": can_pass,
        "succeeded_count": len(succeeded_seats),
        "expected_count": total_seats,
        "distinct_models": len(model_counts),
        "distinct_families": len(families),
        "external_seats": external_seats,
        "fallback_count": fallback_count,
        "reasons": reasons,
        "quota_resets": sorted(set(quota_resets or [])),
    }


def plan_fallbacks(seats, primary_results, pool_fallbacks, policy, allow_degraded_flag=False):
    """Choose distinct fallback seats for failed primaries; skip hopeless runs unless allowed."""
    max_same = int(policy.get("max_same_model", len(seats)))
    used_counts = {}
    failed_models = set()
    exhausted_buckets = set()
    succeeded = []
    failed_indices = []
    quota_resets = []

    for idx, (seat, res) in enumerate(zip(seats, primary_results)):
        if isinstance(res, Exception):
            failed_indices.append(idx)
            failed_models.add(seat_model_key(seat))
            if is_bucket_quota_exhausted(res) and seat.get("quota_bucket"):
                exhausted_buckets.add(seat["quota_bucket"])
            reset = extract_quota_reset(res)
            if reset:
                bucket = seat.get("quota_bucket") or seat["type_name"]
                quota_resets.append(f"{bucket}: resets in {reset}")
        else:
            succeeded.append(seat)
            mk = seat_model_key(seat)
            used_counts[mk] = used_counts.get(mk, 0) + 1

    assignments = {}
    for idx in failed_indices:
        failed_seat = seats[idx]
        raw_candidates = normalize_fallbacks(failed_seat) + list(pool_fallbacks)
        seen_names = set()
        candidates = []
        for c in raw_candidates:
            if c["type_name"] in seen_names or c["type_name"] == failed_seat["type_name"]:
                continue
            seen_names.add(c["type_name"])
            candidates.append(c)
        # Prefer same-family fallback first to preserve external/cross-family balance.
        want_fam = failed_seat.get("family")
        candidates.sort(key=lambda c: 0 if (want_fam and c.get("family") == want_fam) else 1)
        for cand in candidates:
            mk = seat_model_key(cand)
            if mk in failed_models:
                continue
            if cand.get("quota_bucket") and cand["quota_bucket"] in exhausted_buckets:
                continue
            if used_counts.get(mk, 0) >= max_same:
                continue
            assignments[idx] = cand
            used_counts[mk] = used_counts.get(mk, 0) + 1
            break

    quota_resets = sorted(set(quota_resets))
    if assignments and not allow_degraded_flag:
        projected = evaluate_diversity(
            succeeded + list(assignments.values()), len(seats), policy, len(assignments), quota_resets
        )
        if not projected["met"]:
            log(f"Skipping fallback spawns: diversity unrecoverable ({'; '.join(projected['reasons'])})")
            return {}, quota_resets

    return assignments, quota_resets


roster_path = Path.home() / ".config" / "council" / "roster.json"
raw_roster = json.loads(roster_path.read_text(encoding="utf-8")) if roster_path.is_file() else None
preset_key, raw_seats, raw_fallbacks, policy = resolve_roster(
    raw_roster,
    preset_name=requested_preset,
    explicit_seats=args.get("seats"),
    extra_policy=policy_override,
)
seats = [vet(s) for s in raw_seats]
pool_fallbacks = [vet(fb) for fb in raw_fallbacks]

scoring_block = (
    """Scoring rubric (findings-first):
1. First enumerate every concrete in-scope defect in `findings` with severity:
   - `blocker` (-2.0 points): broken correctness, security hole, contradiction, or missing core requirement.
   - `major` (-1.0 point): significant ambiguity, missing boundary/failure handling, or unclear architecture.
   - `minor` (-0.5 point): localized wording, edge-case clarity, or polish issue.
2. For each finding, set `encode` to the lint rule, type, or test that would catch this class of defect mechanically, or `none` if it needs judgment.
3. Compute `score` out of 10 (integer or half-point, e.g. '8.5/10') starting from 10.0 minus your findings deductions. Do not inflate scores or rubber-stamp 10/10 when real flaws exist.
4. Set `satisfied` to true ONLY if no blocker or major issues remain and the work is ready to ship."""
    if is_review
    else "Set `score` to 'no score' (this request is exploratory/non-scored)."
)

prompt = f"""Independent cold-start Council evaluation (Round {round_num}, preset: {preset_key}).

Read the request and target artifacts at: {ctx_path}
Inspect any referenced files directly with your read/search tools to verify claims, boundaries, and edge cases.
Do not edit, create, or delete files. You have no view of the author's conversation or other reviewers' work.
Focus on concrete correctness bugs, edge cases, missing invariants, and simpler alternatives; skip praise.

{scoring_block}
Keep recommendations strictly within the requested scope; do not penalize for out-of-scope feature ideas."""

# NOTE: Gemini's genai.Schema requires scalar `type` strings (e.g. `"string"`).
# Never use JSON Schema union arrays like `["string", "null"]`.
# Keep `findings` BEFORE `score` so structured decoding enumerates defects before scoring.
schema = {
    "type": "object",
    "required": ["findings", "score", "satisfied", "summary", "recommendations"],
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["severity", "title", "detail", "encode"],
                "properties": {
                    "severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
                    "location": {"type": "string"},
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "encode": {"type": "string", "description": "Lint rule, type, or test that would catch this defect class mechanically, or 'none'."}
                }
            }
        },
        "score": {
            "type": "string",
            "description": "Score formatted as '<N>/10' (e.g. '8.5/10'), or 'no score' when unscored."
        },
        "satisfied": {
            "type": "boolean",
            "description": "True if ready to ship without another review round."
        },
        "summary": {
            "type": "string",
            "description": "2-3 sentence overall assessment."
        },
        "recommendations": {
            "type": "array",
            "items": {"type": "string"}
        }
    }
}

def spawn_seat(seat, role_prefix="Council"):
    kwargs = {
        "prompt": prompt,
        "schema": schema,
        "role": f"{role_prefix} · {seat['label']} (R{round_num})",
        "type_name": seat["type_name"],
        "workspace": "inherit",
    }
    if seat.get("model"):
        kwargs["model"] = seat["model"]
    return agent(**kwargs)

async def run_seat(seat, role_prefix="Council"):
    # parallel() cancels sibling items when one raises, so catch per seat.
    try:
        return await spawn_seat(seat, role_prefix=role_prefix)
    except Exception as err:
        return err

phase(f"Round {round_num}: Parallel Council ({preset_key})")
primary_results = await parallel(seats, run_seat)

fb_plan, quota_resets = plan_fallbacks(seats, primary_results, pool_fallbacks, policy, allow_degraded)
fb_results = {}
if fb_plan:
    phase(f"Round {round_num}: Parallel Fallbacks ({len(fb_plan)})")
    fb_items = list(fb_plan.items())
    fb_out = await parallel(fb_items, lambda item: run_seat(item[1], role_prefix=f"Council Fallback S{item[0]+1}"))
    fb_results = {item[0]: res for item, res in zip(fb_items, fb_out)}

delegates = []
succeeded_seats = []
fallback_used = 0
for idx, (seat, res) in enumerate(zip(seats, primary_results)):
    tier = seat.get("model") or seat.get("tier", "agent default")
    used_label = f"{seat['type_name']} ({tier}; intended: {seat['label']})"
    active_seat = seat
    if isinstance(res, Exception) and idx in fb_results:
        fb_seat = fb_plan[idx]
        log(f"{used_label} failed ({res}); retrying on fallback {fb_seat['label']}")
        res = fb_results[idx]
        fb_tier = fb_seat.get("model") or fb_seat.get("tier", "agent default")
        used_label = f"{fb_seat['type_name']} ({fb_tier}; fallback for {seat['type_name']}; intended: {fb_seat['label']})"
        active_seat = fb_seat
        fallback_used += 1
        if isinstance(res, Exception):
            fb_reset = extract_quota_reset(res)
            if fb_reset:
                quota_resets.append(f"{fb_seat.get('quota_bucket') or fb_seat['type_name']}: resets in {fb_reset}")

    if isinstance(res, Exception):
        log(f"{used_label}: ERROR ({res})")
        delegates.append({"delegate": used_label, "error": str(res), "score": "no score", "satisfied": False, "findings": []})
    else:
        succeeded_seats.append(active_seat)
        score_str = res.get("score") or "no score"
        log(f"{used_label}: {score_str} (satisfied={res.get('satisfied')}, findings={len(res.get('findings', []))})")
        delegates.append({"delegate": used_label, **res, "score": score_str})

diversity = evaluate_diversity(succeeded_seats, len(seats), policy, fallback_used, quota_resets)
if diversity["degraded"]:
    log(f"DEGRADED ROUND: {'; '.join(diversity['reasons'])} | quota_resets={diversity['quota_resets']}")

print(json.dumps({
    "preset": preset_key,
    "round": round_num,
    "allow_degraded": allow_degraded,
    "policy": policy,
    "diversity": diversity,
    "delegates": delegates,
}, indent=2))
```

---

## 3. Fallback Execution Path: Parallel `invoke_subagent`

If `run_workflow` is unavailable:

1. Resolve the requested preset from `~/.config/council/roster.json` (or default to `balanced`). Vet each seat the same way `vet()` does above: confirm read-only tools and no MCP inheritance, or replace with `TypeName: "research"` and `Model: "pro"` unless `allow_unverified` is set.
2. Issue **three `invoke_subagent` calls in the same assistant turn** with those `type_name` values. Omit `Model` for a roster seat so its pinned agent model applies; pass `Model: "pro"` for `research` seats.
3. **Stop calling tools** at the end of that turn. Jetski wakes your conversation reactively as each subagent sends its completion message; never sleep or poll.
4. If seats error out, pick distinct fallback seats only (never duplicate one fallback model across multiple seats) and stop as `DEGRADED` if diversity drops below `policy`.
5. For Round 2+, always launch three fresh subagents rather than sending follow-up messages to Round 1's `conversationId`s.

---

## 4. Isolated Execution Sandboxes (`Workspace: "branch"`)

Only when the user explicitly asks the council to **run commands, execute benchmarks, or prototype three competing implementations**:

1. Define a separate custom agent (e.g., `council-sandbox-delegate.md`) whose `tools` list adds write and shell tools alongside `read_file` (with no subagent tools) and `commandExecutionPolicy: sandbox`.
2. Launch each delegate with **`Workspace: "branch"`** (or `workspace="branch"` in `run_workflow`).
3. Each delegate gets its own isolated Git worktree, so edits, lockfiles, and test artifacts do not collide across delegates.
