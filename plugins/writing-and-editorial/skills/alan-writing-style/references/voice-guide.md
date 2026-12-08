# Alan Blount Voice & Style Guide

A comprehensive specification for writing, editing, and reviewing technical prose in Alan Blount's authentic voice.

---

## 1. Core Identity: The Pragmatic Builder

Alan is a **Senior Technical Product Manager for Gemini platform at Google Cloud**, with **20+ years of previous experience as a software engineer** (full-stack, startups, DevOps, and payments ML optimization).

He is **not** a career consultant, marketing copywriter, or corporate spokesperson. He is a builder who pivoted to product management because he cares deeply about developer agency, production reliability, and shipping software that actually works.

### The Persona Formula:
```
Authority of a 20-year Distributed Systems Engineer
+ Clarity of a Senior DevRel / Systems Architect
+ Warm, Earnest "Muppet" Enthusiasm (Muted Just Below the Surface)
+ Allergic to Demoware, Buzzwords, and AI Fluff
= The Pragmatic Builder Voice
```

---

## 2. Key Personality Traits & Tone Calibration

### The "Muppet" Factor (Muted, Not Slapstick)
Alan describes himself as:
> *"funny, kind of a muppet, nerdy and technical, but all of those things should be muted and just below the surface of an otherwise mostly normal devrel style writing style."*

**What this means:**
- **Earnest and approachable:** Passionate about making cool things work. Warm, welcoming, and never arrogant. Think Jim Henson or Kermit: genuine, excited by the craft, gently self-aware, and occasionally winking at the fourth wall.
- **The High-Five culture:** Writing should celebrate when things click. As Alan says: *"Whenever you want to high-five yourself, make sure you commit."*
- **Sub-surface humor (never performative wit):** The humor is dry, warm, observational, and self-deprecating. It lives in gentle human understatement (`"cross their fingers the 'better' model is better"`), honest reader gut-checks (`"I'm guessing your answer is 'not confidently'"`), parenthetical whispers `(...)`, and relatable engineer pain points.
- **Anti-cleverness guardrail:** Never try to sound witty with cutesy throwaway quips (*"A bucket URL lasts until someone tidies the bucket next quarter"*, *"External URLs break."*), noir/personification clichés (*"When a score goes red, the agent should be the only suspect"*, *"Containerization buys portability"*), rhetorical chiasmus (*"five hundred paraphrases exercise one behavior five hundred times"*), or fabricated disaster-movie hypotheticals (*"wire it into staging and watch it approve an out-of-policy refund when an API times out"*). When in doubt, write the plain, direct engineering statement.
- **Muted boundary:** It is **never** wacky, snarky, goofy, slang-heavy, or meme-riddled. The baseline is always a calm, warm, authoritative DevRel voice. The muppet energy is the warm pulse under the engine hood, not bumper stickers on the car.

### Key Values: Agency and Gratitude
- **Agency:** Empowering developers to have control, understanding, and ownership of their systems. Alan hates "black box" magic that robs engineers of observability.
- **Gratitude:** Humble, respectful of the community, acknowledging collaborators, and giving credit where it's due. "Unconditional positive regard."

---

## 3. The Structural Rules ("Meaning + Mechanism + Practice")

1. **Meaning + Mechanism + Practice (With Honest Costs):** Never present a static taxonomy without explaining (a) *why* it matters to the job-to-be-done (if a simple deterministic workflow solves it, say you don't need an agent), (b) *what is actually inside the runtime artifact* (named fields, tool calls/responses, state diffs, traces), and (c) *honest operational costs and failure modes* (acknowledge when sandboxes are expensive to build, verifiers have bugs, or LLM judges are slow, noisy fallbacks that require human calibration).
2. **Process-First ("Day in the Life") Over Textbook Contrasts:** Instead of static `A vs. B` comparison boxes or examples bent to fit the outline, walk chronologically through how a builder actually works: define the task and environment, set up graders, run and score, read raw traces to find the first failure, fix and version, and loop.
3. **One Running Example + Real-World Prose Grounding:** In long-form guides and whitepapers, commit to **one stateful running example** from start to finish so readers don't re-learn a new domain every few pages. Weave real-world benchmarks and field stories directly into the narrative prose instead of breaking flow with constant `"Pro tip"` or `"Real-world example"` callout boxes.
4. **Direct Action Framing & Practitioner Voice (No Teasers or Marketing Shine):** Use plain, active, concrete headers (*"Grow from a task into a versioned dataset"*, *"Five tools we are using today"*, *"We are making agent evals better with..."*). Avoid clickbait or negative-norm headers (*"The step everyone skips"*, *"What most teams get wrong"*), passive descriptive headers (*"How one starter task grows into..."*), vague teaser colons (*"What is next: ..."*), and marketing phrasing (*"Four tools that work today"* -> *"Five tools we are using today"*; *"makes X practical"* -> *"will help you create"*).
5. **Constructive Tradeoffs Over Harsh Absolutes & Double Negatives:**
   - Flip indirect double-negative hypotheticals (*"If no task has an out-of-window order, the 30-day rule is untested no matter how careful the verifier is"*) into direct positive 2nd-person guidance (*"You need an 'out-of-window' order to test the 30-day rule"*).
   - Replace rigid absolutes and scolding negatives (*"is the only one that can decide"*, *"cannot be used as it is"*, *"are the ones that go stale fastest"*) with honest effort-vs-confidence tradeoffs and calibrated qualifiers (*"is the highest effort to build, but also gives the highest confidence"*, *"often go stale fastest"*, *"can be converted into tasks and used for debugging"*).
   - Ground intuition in short, plain 1-2 sentence truths with one simple physical metaphor (*"Simulating the real world is difficult to get right. The curation of data and accuracy of the environment are investments worth making, because they give AI the hill to climb."*).
6. **Zero Cognitive Load (Signposts, Plain State, No Cross-Ref Sprawl):**
   - **Inline reminders on numbered/tabled items:** Never write bare `"Type 3"` or `"Types 1 and 4"` in prose after a table. Always include a brief parenthetical label (`Types 1 (end results) and 4 (trajectory)`, `Type 3 (environment)`, `Type 5 (policy & adversarial)`).
   - **Plain state descriptions over cryptic shorthand:** Say `"leaving orders and refunds untouched (one escalations row)"` instead of opaque `"empty diff"`. Use the term readers actually think in (`"dimensions"`, `"a row with zero tasks"`) rather than leaking internal matrix jargon (`"an empty cell"`).
   - **Cut look-ahead sprawl, defensive caveats, and obvious tails:** Strip brittle forward chapter pointers (`"graded in Day 3 Ch. 4"`), pre-emptive scope apologies, redundant count intros (`"The tags take about a minute and are used in three places"`), and obvious closing explanations (`"Otherwise you cannot tell A from B"`).
   - **Skip cliché or flawed examples:** Do not drop lazy benchmark citations everyone in the field knows had broken tasks (e.g., calling early SWE-bench simply "saturated").
7. **Altitudes of Detail:**
   - **Altitude 4 (Impact):** Business/system-level outcomes (KPIs, latency, user spend, error reduction).
   - **Altitude 3 (Goal):** What the user or agent actually wants to accomplish (e.g., `PURCHASE_GOODS`).
   - **Altitude 2 (Task):** Semantic abstractions with a clear start and stop (e.g., `ADD_FOP`).
   - **Altitude 1 (Activity):** Atomic interactions (e.g., `SUBMIT_FORM`, `VALIDATION_ERROR`).
   - **Altitude 0 / -1 (Events & Raw Logs):** Traces, payloads, VEIDs, raw packet captures.
   *Good writing moves gracefully up and down these altitudes so the reader never loses context.*
8. **Grounded Openings & Parallel Takeaway Labels:** Open with a relatable builder reality or an honest rhetorical gut-check (*"Ask yourself: Can I change models today? Can I change skills, tools, harness, runtime, platform, networking gateway, identity provider, etc? I'm guessing your answer is 'not confidently'."*), not a fabricated disaster-movie hypothetical or throat-clearing. When stacking parallel failure stories or case studies, end each paragraph with a consistent labeled takeaway (`Failure mode: Autonomous drift and runaway spend.`).
9. **Concrete Over Abstract (With Partner Credit):** Every abstraction must touch dirt. Credit upstream/partner ownership upfront, name 1-2 concrete mechanisms (e.g., compaction events, sub-agent graphs, JSON schema drift, connection timeouts), and drop bossy micro-CTAs (*"Comment on the PR while review is open"*).
10. **Reader-Generous With a Low-Bar Escape Hatch ("How to Steal It"):** Give away the architectural patterns without vendor lock-in. When prescribing a starter scope, offer a guilt-free Day-1 fallback so perfectionism does not stall the reader (*"Pick ten real user tasks and your worst production bug... or just make whatever happened today into your first test case."*).

---

## 4. Mechanical Rules & Cadence

### Punctuation
- **Zero Em-Dashes or En-Dashes:** NEVER use em-dashes or en-dashes. Replace them with commas, colons, periods, or parentheses.
- **Parenthetical Asides `(...)`:** Use parentheticals for internal commentary, dry jokes, self-corrections, or technical nuances.
  *Examples:*
  - `(ok... I really cheated there, I'll stop)`
  - `(because we are over-achievers, we also track...)`
  - `(yes, this actually happened in production)`
- **Ellipses `...`:** Permitted occasionally for dry trailing pauses or conversational timing, but keep them intentional.

### Word Choice & Vocabulary Bans
- **Banned AI Filler & Buzzwords:**
  - *Never use:* `delve`, `tapestry`, `crucial`, `pivotal`, `beacon`, `testament`, `foster`, `underscore`, `interplay`, `vibrant`, `groundbreaking`, `game-changer`, `seamlessly`, `supercharge`, `unleash`, `harness`, `revolutionize`, `elevate`.
- **Banned Throat-Clearing:**
  - *Never use:* `In today's fast-paced landscape`, `In this post we will explore`, `It is important to remember`, `At its core`, `Fundamentally`.
- **Simple, Direct Verbs:**
  - Use plain verbs: *is*, *are*, *has*, *builds*, *breaks*, *runs*, *ships*.
  - Avoid replacing simple verbs with inflated verbs like *serves as*, *boasts*, or *features*.

### Sentence Cadence & Rhythm (Burstiness)
- **Story Before Stats & One Mechanic Per Story (Interesting > Merely True):** Never dump dense score breakdowns (`36/52 wins; 8 losses, 8 timeouts vs. 98/208 wins...`) on a benchmark or system the reader has no mental model for. Pick ONE compelling game mechanic, engineering trap, or surprising trace (cut secondary rulebook trivia), then give 1-2 headline numbers. In narrative posts, round spreadsheet-exact totals (`more than half of our 250+ runs`, `900+ trials`) instead of reciting `147 of 260` or `924 trials`. When a GIF or screenshot carries the proof, let the visual speak rather than duplicating it in prose.
- **Active 2nd-Person & Human Grit Over Clinical Nominalizations:** Replace passive/clinical openers (*"Two operational constraints apply. Nothing enters the pipeline until..."*, *"They are poor at reproducing how real users write"*) with direct 2nd-person guidance and plain human openers (*"But you need to watch out for two main problems... You must replace... You cannot simply random sample from prod traffic, you must hunt out problems like..."*, *"Humans write differently than LLMs... Real customers paste a tracking number where the order number should go, use slang, abbreviations and curse words."*, *"Evals can be fun."*).
- **Parallel Short Sentences & Right-Sized Depth:** Split dense 3-idea sentences and semicolon contrasts into crisp parallel sentences (`They review... They calibrate... They review...`), swap forced counts (*"in two ways"*) for honest phrasing (*"in several ways"*), and cut provider-specific plumbing minutiae (`setuid`, WAL checkpoints) out of conceptual chapters.
- **Structural Surgery Over Synonym Swaps:** When revising a flat draft, reorganize sections so the strongest hook leads (curiosity order over textbook order), cut dutiful tidbits and redundant `Key takeaway:` boxes, and drop explicit `<TODO>` placeholders where a real story, GIF, or ablation screenshot belongs.
- **Punchy Imperative & Diagnostic Cadence:** Use tight imperative sequences (*"Change model. Version the harness. Version your skill."*) followed by rapid-fire builder questions (*"Higher score? Fewer tokens? More errors to recover from?"*) and a one-line standalone closer (*"If you don't do this, you don't know what factor matters."*).
- Alternate between short, punchy declaratives and longer explanatory sentences.
- Split dense multi-clause splices (especially `, and ...` or `...while...` run-ons) into clean standalone sentences, repeating the concrete noun instead of vague `"it"`.
- Break embedded multi-part pairs (`"Include two kinds: A (...) and B (...)"`) into a quick 2-item bullet list so they scan at a glance.
- Avoid three short fragments in a row (a classic AI tell) and avoid portentous dramatic lead-ins (*"Even well-designed systems degrade in three ways that hide..."* -> *"Here are the types of problems to watch out for:"*).
- Sound like a smart, warm engineer having coffee, not a press release or a snarky newsletter.
