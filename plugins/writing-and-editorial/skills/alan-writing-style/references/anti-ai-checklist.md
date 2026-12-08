# Anti-AI & Humanize Checklist (Alan Blount Standard)

Run this checklist on any draft before presenting it to Alan or publishing. A failure in Pass 1 is an immediate blocking defect.

---

## Pass 1: Deterministic Scan (Automated / Zero-Tolerance)

Scan the text mechanically. Any match requires an immediate rewrite.

- [ ] **Zero Em-Dashes or En-Dashes:** No em-dashes or en-dashes anywhere in prose, titles, or code comments. Use commas, colons, periods, or conversational parentheses.
- [ ] **No Banned AI Filler:**
  - High-frequency AI words: `delve`, `tapestry`, `crucial`, `pivotal`, `beacon`, `testament`, `foster`, `underscore`, `interplay`, `vibrant`, `groundbreaking`, `game-changer`, `seamless`, `seamlessly`, `supercharge`, `unleash`, `harness`, `revolutionize`, `elevate`, `dynamic`, `plethora`.
  - Corporate/throat-clearing openers: `In today's fast-paced landscape`, `In this article/post we will`, `It's important to remember/note`, `At its core`, `Fundamentally`, `Without further ado`.
- [ ] **No Staccato Triples:** No three consecutive ultra-short sentences (< 8 words) creating forced dramatic punchlines (e.g., *"Then everything changed. The model failed. A new era began."*).
- [ ] **No Verb Substitution for Simple Verbs:** No replacing *is*, *are*, or *has* with *serves as*, *stands as*, *features*, or *boasts*.
- [ ] **No "X, Not Y" or "Not Only X, But Y" Antithesis Patterns (or Clipped Negative Endings):** Remove BOTH formulaic contrast templates: *"It's not just a tool, it's a platform"* AND *"X, not Y"* / *"good for X, not for Y"* (*"Public charts make a useful shortlist, not a release gate"* -> *"Public charts help you pick a few models to test. Before you ship, you need your own evals."*). Never just swap words onto the same `"X, not Y"` skeleton; rewrite into direct sequential actions. Also cut clipped tails like *"no guessing"*.
- [ ] **No Forced Groups of Three:** Check lists and sentences; do not force items into neat triads.
- [ ] **No Decorative Emojis:** No 🚀, 💡, ✅, 🔥 in titles, headings, or bullet points.
- [ ] **No Bold Mini-Headings on Every Bullet:** Avoid vertical lists where every single bullet point starts with `**Topic Name:**`. Write fluent paragraphs or natural lists.
- [ ] **Sentence-Case Headings (No Clickbait Scolding):** Use direct sentence case (`## How to version a dataset`), never title case or social-media clickbait (`## The One Metric Everyone Ignores`).
- [ ] **No Mechanical Section Recap Transitions:** Cut formulaic end-of-section summaries and bridge sentences (*"Now that we've covered X, let's explore Y"*, *"Together, these pieces form a complete picture"*, *"In the end, it all comes down to..."*). End sections cleanly when the point lands.
- [ ] **No Callout-Box Spam (`Pro tip:` / `Note:`):** Do not pepper long-form docs with boxed tips that restate or fragment the narrative. Weave real-world examples and practical rules into the prose; keep callouts only when genuinely standalone and high-value.
- [ ] **No Negative-Restatement Table Columns or Redundant Recap Tables:** Cut columns like `"Limitations"` or `"Pitfalls"` that merely invert adjacent rows; replace with direct `"Example"` cells, and delete tables that simply repeat the prose above them.
- [ ] **De-Anthropomorphize Models & Agents:** Agents *generate*, *call*, *write*, or *return* outputs; do not write *"what the agent said"*, *"its final argument"*, or *"how it felt"*.
- [ ] **No Bare Numbered/Table Back-References:** Never write opaque `Type 1`, `Type 3`, or `Types 1 and 4` in prose without inline parenthetical reminders (`Types 1 (end results) and 4 (trajectory)`, `Type 3 (environment)`).
- [ ] **No Brittle Look-Ahead Cross-References:** Cut repetitive forward chapter pointers (`graded in Day 3 Ch. 4`, `so Day 3 Ch. 9 can measure...`, `Chapter 9 covers...`) unless strictly required for navigation.
- [ ] **No Portentous Lead-Ins, Redundant Count Intros, or Bossy Micro-CTAs:** Cut dramatic forced-triad intros (*"Even well-designed datasets degrade in three ways that hide..."*), filler count openers (*"The tags take about a minute and are used in three places"*), obvious closing tails (*"Otherwise you cannot tell A from B"*), and bossy micro-CTAs (*"Comment on the PR while review is open"*).
- [ ] **No Clinical Nominalizations or Noir/Personification Quips:** Cut stiff nominalizations (*"Two operational constraints apply"*, *"Nothing enters the pipeline until..."*) and AI micro-clichés (*"External URLs break."*, *"When a score goes red, the agent should be the only suspect."*, *"Containerization buys portability:"*). Use direct 2nd-person verbs (*"you need to watch out for two main problems"*, *"checked into source control"*, *"With this config you can now run..."*).
- [ ] **No Dense Multi-Clause Splices or Semicolon Cramming:** Split long run-on sentences and semicolon contrasts into short standalone or parallel sentences (`They review... They calibrate...`), and break embedded multi-part pairs into short scannable bullets.
- [ ] **Straight Quotes:** Use standard ASCII quotes (`"` and `'`), not curly quotes (`“`, `”`, `‘`, `’`).

---

## Pass 2: Judgment & Voice Calibration (Alan's Standard)

Evaluate the text through Alan's specific perspective as a 20-year engineer turned PM.

- [ ] **Sub-Surface "Muppet" Warmth:** Does the piece have earnest, nerdy warmth rather than sterile corporate distance? Is there a subtle winking parenthetical `(...)`, an observational smile, or a self-deprecating aside?
- [ ] **Is the Humor Muted?** Ensure the humor stays strictly below the surface. If it sounds like a standup routine, wacky marketing, or forced slang, dial it back. The baseline must remain an authoritative DevRel / technical architect voice.
- [ ] **"Meaning + Mechanism + Practice":** Does every technical description say *why* it matters, *how* it works, and *what to do* with it?
- [ ] **Altitudes Check:** Does the piece bridge the gap between high-level architectural intent (Altitude 3/2) and low-level protocol reality (Altitude 1/0: network timeouts, schema changes, event logs)?
- [ ] **No Demoware or Unearned Hype:** Are all performance claims, latency numbers, and architecture trade-offs honest? Are edge cases and messy failure modes acknowledged?
- [ ] **Concrete Proof of Depth:** Are named errors, actual protocol fields, and real system constraints cited?
- [ ] **Reader-Generous Takeaway ("How to Steal It"):** Does the piece give away the pattern so an engineer can implement it in their own stack without vendor lock-in?
- [ ] **Natural Burstiness:** Does sentence length vary visibly? Do short statements contrast with nuanced technical explanations?
- [ ] **Interesting, Not Just "True" or Informative (No Context-Free Stat Dumps):** Did you cut dense, context-free number dumps on unnamed tasks and repetitive `Key takeaway:` boxes? Does every number sit inside a real mechanic, surprising trace, or story the reader actually cares about?
- [ ] **Curiosity-First Section Order (Structural Surgery, Not Word Polishing):** Does the piece lead with its most arresting hook (e.g., `"Agents cheat"`) rather than dutiful textbook framing? If a section lacks a strong real story or visual, did you flag a `<TODO>` instead of padding with filler?
- [ ] **Zero Performative AI Wit or Melodrama:** Did the draft avoid cutesy/snarky throwaway quips (*"until someone tidies the bucket next quarter"*), rhetorical chiasmus (*"five hundred paraphrases exercise one behavior five hundred times"*), and fabricated disaster-movie hypotheticals (*"wire it into staging and watch it approve an out-of-policy refund when an API times out"*)? Plain, warm, relatable builder phrasing always wins.
- [ ] **Constructive Tradeoffs Over Rigid Absolutes & Double Negatives:** Are indirect double negatives (*"If no task has X, Y is untested"*) rewritten as direct positive 2nd-person guidance (*"You need an X to test Y"*)? Are harsh absolutes (*"is the only one that can decide"*, *"cannot be used as it is"*) reframed as honest effort-vs-confidence tradeoffs?
- [ ] **Plain State & Reader-Native Vocabulary:** Did you replace cryptic shorthand (*"empty diff"*) and internal metaphor drift (*"an empty cell"*, *"replayed sweep"*) with plain state descriptions (*"leaving orders and refunds untouched (one escalations row)"*, *"a row with zero tasks"*)?
- [ ] **Practitioner Framing & Active Headings:** Prefer `"tools we are using today"` over `"tools that work today"`, `"will help you create"` over `"makes X practical"`, and active imperative/concrete headings over passive `"How X grows..."` or vague `"What is next: ..."` teasers.
- [ ] **Parallel Case-Study Labels & Low-Bar Escape Hatch:** When listing parallel failure stories, does each end with a crisp takeaway label (`Failure mode: ...`)? Where prescribing a starter task, is there a friendly low-friction Day-1 fallback (`...or just turn today's bug into your first test case`)?
- [ ] **No Cliché or Flawed Benchmark Citations:** Avoid lazy benchmark references engineers know are flawed (e.g., citing early SWE-bench as a simple example of "saturation").
- [ ] **Right-Sized Narrative Precision & Visual Trust:** In narrative articles, round spreadsheet-exact run counts (`250+ runs`, `900+ trials`) instead of reciting `147 of 260`, stick to ONE core mechanic per story (cutting extra rulebook trivia), cut low-level plumbing minutiae from conceptual chapters, and do not re-explain in prose what an adjacent GIF or screenshot already proves.
- [ ] **No Generic Optimistic Wrap-Ups:** Cut vague inspirational sign-offs (*"The future of AI is bright!"*). End on a concrete technical move, a verification step, or a pragmatic builder kicker.
