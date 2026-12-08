# Anti-AI Checklist (Alan Blount / @GoogleCloudTech Edition)

Run this checklist on every draft before presenting it to Alan. Fix all failures and re-run.

The standard: *"Reads like a seasoned Google Cloud systems engineer wrote it, delivers genuine architectural depth, avoids all AI writing tells, and makes a skeptical developer nod and think: 'Yeah, that is exactly how it breaks in production.'"*

---

## Pass 1: Deterministic Scan (Zero Tolerance)

Grep the draft mechanically. Any match is an immediate blocking failure.

- [ ] **Zero Em-Dashes or En-Dashes:** No em-dashes or en-dashes anywhere in prose, headers, or code comments. Use commas, colons, periods, or parentheses.
- [ ] **No Banned AI Filler Words:**
  - `delve`, `tapestry`, `crucial`, `pivotal`, `beacon`, `testament`, `foster`, `underscore`, `interplay`, `vibrant`, `groundbreaking`, `game-changer`, `seamless`, `seamlessly`, `supercharge`, `unleash`, `harness`, `revolutionize`, `elevate`, `dynamic`, `plethora`.
- [ ] **No Corporate Throat-Clearing Openers:**
  - `In today's fast-paced AI landscape`, `In this article/post we will`, `It is important to note`, `At its core`, `Fundamentally`, `Without further ado`.
- [ ] **No Staccato Triples:** No three consecutive short (< 8 words) sentences creating artificial drama.
- [ ] **No Verb Inflation for Simple Verbs:** No *serves as*, *stands as*, *features*, or *boasts* where *is*, *are*, or *has* belongs.
- [ ] **No "X, Not Y" or "Not Only X, But Y" Antithesis Patterns (or Clipped Negation):** Cut BOTH *"not only... but also"* AND *"X, not Y"* / *"good for X, not for Y"* (*"Public charts make a useful shortlist, not a release gate"* -> *"Public charts help you pick a few models to test. Before you ship, you need your own evals."*). Break the contrast skeleton into direct sequential actions instead of rewording inside it. Also cut clipped tails like *"no guessing"*.
- [ ] **No Forced Groups of Three:** Check lists and sentences; do not artificially group ideas in triads.
- [ ] **No Decorative Emojis:** No 🚀, 💡, ✅, 🔥 in titles, headings, or bullet items.
- [ ] **No Bold Mini-Headings on Every Bullet:** Avoid lists where every bullet begins with `**Label:**`.
- [ ] **Correct Byline:** Must be placed mid-intro, bolded: `By Alan Blount (@zeroasterisk)`.
- [ ] **Collective Voice (Not Diary):** Channel voice is collective `we` (the team) + `you` (the developer). No personal diary voice (`"I installed it on my Mac"`).
- [ ] **Sentence-Case Headings:** Use sentence case (`## Building resilient agent loops`), not title case.
- [ ] **No Bare Table/Number Back-References or Look-Ahead Sprawl:** Always include inline label reminders (`Type 3 (environment)`) when citing numbered types, and cut brittle forward chapter pointers.
- [ ] **No Portentous Lead-Ins, Redundant Count Intros, or Bossy Micro-CTAs:** Cut dramatic forced-triad lead-ins, filler count openers (*"used in three places"*), obvious closing tails (*"Otherwise you cannot tell A from B"*), and bossy micro-CTAs (*"Comment on the PR while review is open"*).
- [ ] **No Dense Multi-Clause Splices:** Split long run-ons into short standalone sentences, and break embedded multi-part pairs into short bullets.
- [ ] **Straight Quotes:** Standard ASCII quotes (`"` and `'`), not curly quotes.

---

## Pass 2: Judgment & Voice Calibration

Evaluate the draft against Alan's Pragmatic Builder perspective.

- [ ] **Cold Open Kills an Assumption:** The opening 1-2 sentences immediately challenge a common naive belief or highlight a real production tension.
- [ ] **Muted "Muppet" Warmth:** Does the draft contain subtle, earnest builder warmth? Are there 1-2 understated parenthetical asides `(...)` or self-deprecating touches that make it unmistakably human?
- [ ] **Is the Humor Sub-Surface?** The humor must stay strictly below the surface. The baseline tone is that of a serious, highly capable DevRel technical architect.
- [ ] **Proof-of-Depth Specifics Are Real:** Grounded in real protocol fields, exact error names, concrete token numbers, or firsthand dogfooding data.
- [ ] **"Meaning + Mechanism + Practice":** Every architecture decision explains why it matters to the developer, how it works, and what to do with it.
- [ ] **Altitude Transitions:** Smooth movement between high-level developer objectives and low-level protocol reality.
- [ ] **Every Section Ends with "How to Steal It":** Hands the reader a concrete, sized pattern they can apply in their own stack.
- [ ] **Synthesis Beat Outranks the List:** The article elevates above a simple listicle to reveal a unifying architectural insight.
- [ ] **No Overclaiming:** Unconfirmed numbers are marked "illustrative". Nuances and compromises are stated plainly.
- [ ] **Interesting, Not Just "True" (No Context-Free Stat Dumps or Redundant Visual Recaps):** Every stat is earned by ONE concrete mechanic, trace, or twist the reader cares about. Round spreadsheet counts (`250+ runs`, `900+ trials`) in narrative prose, cut extra rulebook trivia and redundant `Key takeaway:` boxes, let screenshots/GIFs speak without repeating them in prose, and order sections by curiosity hook.
- [ ] **Zero Performative AI Wit or Melodrama:** No cutesy throwaway jokes, rhetorical chiasmus, or fabricated disaster-movie hypotheticals. Plain, relatable builder reality beats forced cleverness.
- [ ] **Constructive Framing & Plain State:** Flip indirect double negatives into direct positive guidance, replace rigid absolutes with effort-vs-confidence tradeoffs, use practitioner phrasing (`"tools we are using today"`), and replace cryptic shorthand (`"empty diff"`) with plain state descriptions.
- [ ] **Parallel Takeaway Labels & Low-Bar Escape Hatch:** Parallel failure stories end with crisp labels (`Failure mode: ...`), and starter CTAs offer a guilt-free Day-1 fallback where appropriate.
- [ ] **Actionable Closer:** Closes with a runnable verification command, a repo link, or a pragmatic builder kicker, never generic optimism.
