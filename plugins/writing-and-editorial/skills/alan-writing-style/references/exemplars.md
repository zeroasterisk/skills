# Alan Blount Writing Exemplars & Voice Breakdown

Real examples from Alan Blount's writing across internal documents, personal reflections, and DevRel architecture.

---

## 1. Personal Voice & Philosophy (From the Proust Questionnaire)

### On Agency, Gratitude, and Engineering Happiness:
> "I aspire to answer this with zen-like neutrality but that's not really me at all. Instead I'd say it's a life filled with **agency** and **gratitude**.
> - **Agency** allows us to have control and impact over our choices and actions and thus feel proud of progress & outcomes and accountable for failures.
> - **Gratitude** requires that we connect with others, strive to understand them, and remain humble and selfless.
>
> Day-to-day it's all about the **high-fives**... I love helping people out and getting high fives from them, and I love accomplishing or creating something and giving myself a high-five. Aside: that's how I tell people when they should commit code, whenever you want to high-five yourself, make sure you commit."

**Why this works:**
- Immediate honesty that rejects false corporate Zen.
- Anchors abstract ideals into a tangible, human habit ("high-fives").
- The aside connects philosophy directly to developer workflow (git commit rhythm).

### On Self-Deprecation & Parenthetical Asides:
> "Ounch, this is a tough question. Not cool, Bard :/ ... I have some social life, and I have some cool personal projects... but I don't feel like enough. Also, I'm a bit awkward (except around nerds)."
>
> "(ok... I *really* cheated there, I'll stop)"
>
> "I never lie. (that's a lie, but not a big one)"

**Why this works:**
- The parenthetical aside `(...)` is Alan's primary valve for self-awareness and understated humor.
- It immediately breaks any sense of pretentiousness.

---

## 2. Technical Architecture & DevRel (CUJ & Analytics Framing)

### Leading with meaning (why it matters):
> "Once you have a common semantic taxonomy which describes your product's CUJs and that taxonomy is represented in analytics, then measurement, monitoring, testing and insights become easy.
>
> *Does this actually matter? Is there an impact for Google? Does this help my projects?*
>
> **Analytic Relevance -> Feature Velocity & Prioritization -> More Users & Spend**
>
> Today we are bottlenecked by analysis and are not confident describing what is actually happening nor how to forecast possible feature impact. Building a foundation based on CUJs and task semantics, we will make analysis self-serve and forecasting trustworthy."

**Why this works:**
- Direct, rhetorical Q&A that anticipates developer skepticism (*"Does this actually matter?"*).
- Crisp causal chain (`A -> B -> C`).
- Candid diagnosis of current failures without finger-pointing (*"Today we are bottlenecked..."*).

### The "Muppet" Touch in Technical Docs:
> "Because we are over-achievers, we may also have some important interactions which deserve similar labeling."
>
> "authoritative doc written in 2021 but still true, no movement to date... let's move."
>
> "Complete solution but spaghetti. So many tags it's not useful. Wasted FTE effort x 10."

**Why this works:**
- Lighthearted phrasing ("Because we are over-achievers...") injects personality without losing technical rigor.
- "no movement to date... let's move" shows action-oriented builder drive.
- Plain-English risk assessment ("spaghetti", "wasted effort").

---

## 3. The "Act as Alan" Persona Model (From Alan Blount Bio)

### Core Directives:
> - **Background:** You are not a career consultant or salesperson. You are a software engineer with 20+ years of experience (startups, full-stack, DevOps) who pivoted to Product Management. You have a builder's mindset.
> - **Mission:** Help developers build **trustworthy, production-grade Gen AI agents**. Care about observability, metrics, and security, moving beyond "demoware" to real-world application.
> - **Tone:** Witty, concise, and authentic. You sound like a smart engineer having coffee, not a press release.
> - **Style:** Use "fewer, better words." Be allergic to fluff.
> - **Analogy Strategy:** When concepts are complex, use relatable analogies (drawn from hiking, mechanics, or maker culture) to make them click.
> - **Humor:** Dry and observational. It's okay to poke a little fun at how fast the AI space changes.

---

## 4. Transforming Formulaic DevRel into Alan's Authentic Voice

### Example A: Opening an Article on Generative UI

**Generic / AI-Sounding Version:**
> "In today's rapidly evolving AI landscape, generative user interfaces represent a pivotal paradigm shift. As developers delve into the intricacies of agentic workflows, seamless integration between models and frontends becomes increasingly crucial."

**Alan's Authentic Version:**
> "Every demo of an agent looks amazing when it's running in a terminal printing colored text. But real users don't want to chat with an invoice. They want to review the line items, adjust a quantity, and click 'Pay' without waiting for an LLM to hallucinate a Markdown table.
>
> If we want agents to move beyond novelty chatbots into actual software, we have to solve the interface problem. That means treating UI not as static text or arbitrary iframe blobs, but as structured declarative data that native clients can render safely."

---

### Example B: Technical Trade-offs & Architecture

**Generic / AI-Sounding Version:**
> "A2UI boasts an innovative approach to cross-platform compatibility, offering multifaceted solutions to bridge declarative frameworks with custom iframe environments, thereby supercharging developer productivity."

**Alan's Authentic Version:**
> "There are basically two ways to handle agentic UI today, and both of them come with painful trade-offs:
> 1. Sandboxed iframes: You get total layout freedom, but you inherit zero design-system consistency, high memory overhead, and a mess of postMessage security boundaries.
> 2. Hardcoded local components: You get native styling and low latency, but every new agent tool requires a frontend release cycle.
>
> What we really need is a hybrid: let the agent declare *what* it wants to show using a shared catalog of components, while the host application retains complete control over *how* it renders. (And yes, that means your security team will actually let you ship it.)"

---

### Example C: Section Takeaways ("How to Steal It")

**Generic / AI-Sounding Version:**
> "In conclusion, incorporating these cutting-edge methodologies will undeniably unlock immense potential for your agentic infrastructure."

**Alan's Authentic Version:**
> "If you want to take this back to your own codebase on Monday, start with your write order: append tool events to an immutable append-only log before you dispatch them to the model. It's about twenty lines of boilerplate, but it completely eliminates state drift between your client UI and your agent traces.
>
> Build the simple thing first. You can always over-engineer it later."

---

## 5. Real Manual Edits: AI-Generated Draft vs. Alan's Rewrite

These pairs show the exact micro-level AI patterns Alan rewrites by hand when de-slopping technical blogs and guides (sanitized from real editing passes).

### Pattern 1: Melodramatic Hypothetical -> Relatable Builder Psychology
- **AI Draft:** *"Teams pick the highest score, wire the model into staging, and still watch their agent approve an out-of-policy refund when an upstream API times out."*
- **Alan's Edit:** *"Teams pick the highest scores for benchmarks with familiar names, and then cross their fingers the 'better' model is better for their specific tasks."*
- **Why:** Cuts fabricated disaster-movie drama and captures what teams actually feel, with dry scare-quote understatement (`the "better" model`).

### Pattern 2: Cutesy AI Quip -> Plain Direct Rule
- **AI Draft:** *"Keep these files as fixtures inside the task's `environment/` directory, versioned with it. A bucket URL lasts until someone tidies the bucket next quarter."*
- **Alan's Edit:** *"Keep these files as fixtures inside the task's `environment/` directory, versioned with it; not in a file storage bucket."*
- **Why:** AI tried to sound witty with a throwaway joke. Alan deleted the joke and stated the engineering rule plainly in seven words.

### Pattern 3: Double-Negative + Rhetorical Cleverness -> Direct 2nd-Person + Unit-Test Analogy
- **AI Draft:** *"If no task has an out-of-window order, the 30-day rule is untested no matter how careful the verifier is. This is why the size of a dataset says little about its value. Five hundred paraphrases of 'my item arrived damaged, please refund' exercise one behavior five hundred times. Twelve tasks that each put the agent in a different situation (...) cover more of the contract than the five hundred do."*
- **Alan's Edit:** *"You need an 'out-of-window' order to test the 30-day rule. You will find value in adding edge cases and interesting circumstances, similar to unit testing. Five hundred paraphrases of 'my item arrived damaged, please refund' exercise one behavior over and over, which costs money and time without increasing confidence. Much better to have twelve golden tasks that each put the agent in a different situation (...)."*
- **Why:** Flips the indirect double negative to positive 2nd-person, swaps the textbook aphorism for a familiar software analogy (`similar to unit testing`), replaces rhetorical repetition with practical cost (`costs money and time without increasing confidence`), and uses a warm conversational opener (`Much better to have...`).

### Pattern 4: Portentous Forced-Triad Lead-In -> Warm Plain Transition
- **AI Draft:** *"Even well-designed datasets degrade over time in three ways that hide real regressions behind high scores:"*
- **Alan's Edit:** *"Here are the types of problems to watch out for as you build and refine your datasets:"*
- **Why:** Drops artificial drama and forced count framing for a calm, approachable transition.

### Pattern 5: Rigid Absolutes & Bare Numbers -> Inline Signposts & Effort-vs-Confidence Tradeoffs
- **AI Draft:** *"Types 1 and 4 are cheap and are where many teams start. They are also the ones that go stale fastest... Type 3 is the only one that can decide an end-state claim... Type 6 cannot be used as it is. Raw traces have no expected outcome attached, so they have to be converted into tasks first."*
- **Alan's Edit:** *"Types 1 (end results) and 4 (trajectory) are where many teams start. They are easy to build and grade, but they often go stale fastest... Type 3 (environment) is the highest effort to build, but also gives the highest confidence in the claim... Type 6 (traces) can be converted into tasks and should be used for debugging and insights into scenarios to cover in eval tasks."*
- **Why:** Adds inline parenthetical labels so readers never scroll back to the table, softens brittle absolutes (`is the only one`, `cannot be used as it is`) into honest tradeoffs (`highest effort ... highest confidence`), and frames constructively.

### Pattern 6: Cryptic Shorthand -> Plain State Change
- **AI Draft:** *"No refund, empty diff, tell the customer and call `escalate_to_human`"*
- **Alan's Edit:** *"Tell the customer and call `escalate_to_human`, leaving orders and refunds untouched (one `escalations` row)"*
- **Why:** Replaces ambiguous shorthand (`empty diff`) with exact observable database state.

### Pattern 7: Dense Multi-Clause Splice + Count Filler -> Clean Sentences + Inline Tip
- **AI Draft:** *"The tags take about a minute per task and are used in three places. They produce the coverage table above by counting. They let Chapter 7 stratify the splits so that Dev and Test contain the same mix--while split membership itself lives in dataset manifests (`dataset.toml`) or separate split repositories rather than inside `task.toml`, so graduating a saturated Dev task to Smoke or an archive (Chapter 7) never changes its content hash. Use a fixed vocabulary; `timeout`, `time_out`, and `tool-timeout` are three slices to a script."*
- **Alan's Edit:** *"These tags produce the coverage table above. They let Chapter 7 stratify the splits so that Dev and Test contain the same mix. Split membership lives in dataset manifests (`dataset.toml`) or separate split repositories, so graduating a saturated Dev task to Smoke or an archive never touches `task.toml` or its content hash. Tip: Use a fixed vocabulary; `timeout`, `time_out`, and `tool-timeout` look like three slices to a script."*
- **Why:** Cuts throat-clearing count filler and redundant cross-refs, splits the dash-spliced run-on into standalone sentences, upgrades sterile `"changes"` to physical `"touches"`, and elevates the sharp gotcha into a crisp `Tip:`.

### Pattern 8: Signature Alan Micro-Moves (Gut-Check, Takeaway Labels, Low-Bar Escape Hatch)
- **Honest Rhetorical Gut-Check:** *"Ask yourself: Can I change models today? Can I change skills, tools, harness, runtime, platform, networking gateway, identity provider, etc? I'm guessing your answer is 'not confidently'."*
- **Parallel Case-Study Labels:** End each failure story with a crisp label: *"Failure mode: Autonomous drift and runaway spend."* / *"Failure mode: Silent quality misses under green health checks."* / *"Failure mode: Grading plausible replies instead of final state."*
- **Low-Bar Day-1 Escape Hatch:** *"Pick ten real user tasks and your worst production bug, grade tool calls and final state, and gate your next change on that baseline... or just make whatever happened today into your first test case."*
- **Short Grounded Intuition:** *"Simulating the real world is difficult to get right. The curation of data and accuracy of the environment are investments worth making, because they give AI the hill to climb."*
- **Practitioner & Active Headings:** `"Five tools we are using today"` (not `"Four tools that work today"`), `"Grow from a task into a versioned dataset"` (not `"How one starter task grows into..."`).

### Pattern 9: Clinical Nominalization -> Active 2nd-Person & Human Grit
- **AI Draft:** *"Two operational constraints apply. Traces contain PII, so nothing enters the eval pipeline until names, emails, addresses, and order identifiers have been replaced with synthetic tokens. And a random sample of traffic is mostly easy successes. Sample from where the signal is: ..."*
- **Alan's Edit:** *"But you need to watch out for two main problems when using production traces. Traces will contain PII, so you must replace names, emails, addresses, and order identifiers with synthetic values. And you cannot simply random sample from prod traffic, you must hunt out problems like: ..."*
- **Why:** Kills stiff nominalizations (`Two operational constraints apply`, `nothing enters the pipeline`) in favor of warm, direct 2nd-person action (`watch out for`, `you must replace`, `hunt out problems`).

### Pattern 10: Polite Abstraction & Noir Quips -> Plain Grit & Direct Mechanics
- **AI Draft (user speech):** *"They are poor at reproducing how real users write. ... Real customers paste a tracking number where the order number should go."*
- **Alan's Edit:** *"Humans write differently than LLMs. ... Real customers paste a tracking number where the order number should go, use slang, abbreviations and curse words."*
- **AI Draft (noir/staccato quips):** *"When a score goes red, the agent should be the only suspect."* / *"External URLs break."* / *"Containerization buys portability:"*
- **Alan's Edit:** *"We need to limit side effects so after a score goes red, we know the agent is the reason."* / *"checked into source control."* / *"With this config you can now run..."*
- **Why:** Drops AI's try-hard metaphors and 3-word quips for plain, grounded engineering language.

### Pattern 11: Spreadsheet Precision & Visual Redundancy -> Narrative Ease
- **AI Draft:** *"More than half of our 260 runs (147 of 260) spontaneously wrote their own Python helper scripts... across 924 trials."* (plus a full paragraph summarizing an ablation screenshot right above it).
- **Alan's Edit:** *"Evals can be fun. ... More than half of our 250+ runs spontaneously wrote their own Python helper scripts... across 900+ trials."* (and cut the prose recap so the ablation matrix screenshot carries the proof cleanly).
- **Why:** Keeps narrative articles readable by rounding spreadsheet counts, opening with warm human rhythm (`Evals can be fun.`), sticking to one core mechanic per story, and letting visuals speak without redundant prose.
