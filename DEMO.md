# Walkthrough narration

Target length: 2–3 minutes. Record your screen and narrate in your own words. Keep the local `.env` closed. Run the two CLI commands from the README once before recording so the sample briefs are ready to open.

**0:00–0:25 · The problem and the graph**

“Talent Market Scout helps a hiring manager see which employers are advertising a role, which skills repeat, and whether listed pay supports a recommendation. Here is the LangGraph flow. The first decision checks whether the request is specific enough. The second checks whether we have enough relevant, deduplicated ads to stop searching.”

**0:25–0:55 · Pause and resume**

Start with `Engineer` and `Remote`. Show the two questions. “Engineer is too broad, and remote work still has eligibility restrictions. This node calls `interrupt()`. The UI sends my answers back through `Command(resume=...)` with the same thread ID. The graph saves the answers and checks the request again.” Enter `Data Engineer` and `United Kingdom`. Point out how the clarified country sets the pay currency to GBP. While it runs, show the corresponding saved sample.

**0:55–1:25 · Tool calls and retrieval**

Open the fetch and routing nodes in `scout/graph.py`. “The model selects a title and a page through a bound jobs tool. The graph enforces the allowed scope, deduplicates by ID and fingerprint, and broadens the search to 60 and then 90 days if evidence stays thin. The search log identifies each call and its result.”

**1:25–2:00 · Trace a claim**

Open the clear-request brief. “Analysis uses small parallel batches. The model returns evidence per posting, and Python checks the evidence and calculates the counts and pay percentiles. Here is a finding, its supporting posting ID, and the corresponding source link. JSON and Markdown are views of the same brief.”

**2:00–2:30 · Discuss limits**

“The public remote feed can be thin. The pay band needs at least five comparable postings, and the briefing identifies the sample size. The outlook describes competition for attention using ad activity. To estimate actual hiring difficulty I would add applicant and time-to-fill data. My first extension would be a labeled evaluation across different roles and geographies.”

## Interview rehearsal

- **What survives the pause?** The request and pending questions are in the checkpoint. Both clients keep the thread configuration and resume it with a `Command` containing answers keyed by field. A new thread ID would start a different run.
- **How do the two retry policies differ?** Search broadening adds up to two evidence-gathering rounds. The API client handles one short transient HTTP retry per request. The batch node separately retries malformed model extraction once.
- **Where do the numbers come from?** Match the insight’s posting IDs to the JSON evidence rows. Python counts unique records, canonical skill names and pay observations. Annual pay quartiles use observed per-posting range midpoints.
- **What breaks first in a small market?** Counts get noisy, skill recommendations thin out and usable pay may disappear. The brief preserves the sample and flags the missing support. If the interviewer picks a city, use Adzuna and set the corresponding country code.
- **How did you test volume without spending on 230 live listings?** A fixture feeds 230 unique records into the real graph. A model double exercises tool selection and batch schemas. The merge assertion checks that all 230 IDs appear exactly once.
