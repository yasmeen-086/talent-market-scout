# Talent Market Scout · Design write-up

## Architecture

The graph separates understanding the request, collecting postings, analysing evidence, and writing the brief. A typed request and clarification transcript preserve what the hiring manager asked for. The plan, search round, and source log capture how we searched. A stable posting ID and an employer/title/location fingerprint deduplicate across queries. The model supplies title alternatives and chooses complementary API tool calls within an approved scope. The graph owns the retry decision. It widens the date window and enables synonyms at most twice, then reports the evidence available.

`Send` hands up to 12 postings to each analysis task. The model assesses relevance and extracts skills and base pay with literal quotes. The merge uses posting IDs, and Python computes counts, pay quartiles, and the share disclosing salary. This keeps every statistic tied to specific postings. One validated brief drives both output formats.

## Human in the loop

The intake edge routes vague requests into `clarify`. An `interrupt()` checkpoints the thread and returns targeted questions. The CLI and Streamlit UI both send answers through `Command(resume=...)` on the original `thread_id`. After adding the answers to the transcript, the graph assesses the revised request again. An incomplete answer can therefore trigger a narrower follow-up. The clarify node has no external side effect to repeat when it resumes.

## Failure modes

The jobs API describes a sample of ads. Sparse or remote-biased results can underrepresent the local market. The outlook is a demand-side planning proxy because postings alone provide no candidate supply or time-to-fill evidence. Short descriptions and alias mistakes can hide skills. Duplicate fingerprints can also combine similar requisitions. Currency or period ambiguity reduces usable compensation data. A transient API failure gets a short retry. If it persists, the brief keeps partial results and records the failure. Failed model extraction is flagged and falls back to exact-title matching and a limited skill dictionary.

## What I would build next

First, I would label a small cross-role benchmark and measure title relevance, duplicate detection, and skill and salary extraction, especially on sparse requests. Next, I would add a persistent checkpointer so users can resume after a restart. For a stronger outlook, I would validate a demand-and-supply measure against applicant counts and time-to-fill before presenting it as hiring difficulty.
