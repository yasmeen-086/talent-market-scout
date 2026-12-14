# Talent Market Scout

Turn a role and hiring location into a short market brief backed by public job postings. The agent asks for clarification when it needs it, then reports posting volume, recency, employers, comparable pay, and requested skills. Each finding includes a confidence label and the posting IDs behind it.

[Open the live Streamlit demo](https://yasmeen-scout-demo.streamlit.app/) · [Verified sample briefs](samples/)

## Run locally

Use Python 3.11 or newer and an OpenAI API key with access to the configured model.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `OPENAI_API_KEY` in `.env`. Defaults are `OPENAI_MODEL=gpt-4o-mini` and `JOBS_SOURCE=remotive`. Both Remotive and Himalayas provide remote listings without a jobs API key. Use `--source himalayas` for the same job source as the hosted app. For city or metro searches, set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`, select `--source adzuna`, and supply a supported two-letter `--country`.

```sh
python -m scout --role "Data Engineer" --location "United States" \
  --source himalayas --work-mode remote --target 10 --output runs/clear

python -m scout --role "Engineer" --location "Remote" \
  --source himalayas --work-mode remote --target 10 --output runs/ambiguous

python -m scout --role "Data Analyst" --location "Bangalore" \
  --source adzuna --country in --currency INR --output runs/bangalore
```

For the second command, try `Data Engineer` and `United Kingdom` at the prompts. The output directory receives `brief.md` and `brief.json`. Both formats come from the same Pydantic object. The JSON includes full posting IDs behind each finding, all countable evidence rows, and the search log. Live results vary as listings change.

To run the optional web interface or the tests:

```sh
python -m pip install -r requirements-dev.txt
streamlit run app.py
# From another terminal with the virtual environment activated
python -m pytest -q
```

### Run with a local model

An OpenAI-compatible endpoint can be used in place of a hosted API. For example, start a recent llama.cpp server with a Qwen 2.5 Instruct GGUF and enable its tool template.

```sh
llama-server -m /path/to/qwen2.5-3b-instruct-q4_k_m.gguf --jinja \
  --host 127.0.0.1 --port 8097 --ctx-size 8192 --parallel 1 --alias qwen2.5-3b-instruct
```

With the server running, set these values for the CLI or Streamlit process. The placeholder key is for the local server.

```sh
export OPENAI_BASE_URL=http://127.0.0.1:8097/v1
export OPENAI_MODEL=qwen2.5-3b-instruct
export OPENAI_API_KEY=local
```

[llama.cpp tool-calling documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md)

## How the graph runs

```mermaid
flowchart LR
    A[Assess request] -->|Needs specifics| B[Clarify with interrupt]
    B -->|Resume same thread| A
    A -->|Clear| C[Plan title search]
    C --> D[Fetch and deduplicate]
    D -->|New postings| E[Analyse batches with Send]
    D -->|Empty batch| F{Enough relevant postings?}
    E --> F
    F -->|Below target and rounds remain| G[Broaden search]
    G --> D
    F -->|Enough, exhausted, or API outage| H[Write brief]
```

- **Assess and clarify.** A typed request carries role, location, country, seniority, work mode, pay currency, and target. Known generic job titles and vague locations trigger targeted questions. If an answer remains vague, the graph asks about the unresolved field. The CLI and app keep the graph and `thread_id` alive between `interrupt()` and `Command(resume=answers)`.
- **Plan and fetch.** The model supplies close title variants using structured output, then selects complementary title/page combinations through a bound LangChain `@tool`. Code enforces approved titles and page bounds and includes the requested title. Below target, the window expands from 30 to 60 to 90 days and synonyms become eligible. Location and stated constraints carry through each round.
- **Analyse and merge.** `Send` runs groups of up to 12 postings in parallel. The model judges relevance and returns skill and pay evidence per posting in a validated schema. Code checks posting IDs and literal evidence quotes. Posting IDs and employer/title/location fingerprints remove duplicates before analysis.
- **Report.** Python computes counts and percentiles. Skill aliases merge across batches and each skill counts once per posting. The report includes the median and quartiles of comparable annual pay midpoints starting at two observations. The client-facing salary recommendation needs five. Mixed or ambiguous currencies are excluded, and hourly rates use 2,080 hours per year.

The graph state is defined in [scout/schema.py](scout/schema.py). The request, questions, and transcript are intake state. The plan, reference date, round, seen-posting map, search log, and pending rows track collection. Evidence and notes use append reducers for parallel batch results. The final brief is written after the batches join.

## Limitations

- The public Remotive feed is small, remote-only, and delayed. Geographic matching uses the feed's explicit eligibility tags and worldwide listings. Adzuna covers local roles, but its snippets can omit skills or salary context. Explicit work-mode and seniority filters are conservative.
- Counts describe the retrieved sample. The outlook uses posting activity and employer spread as a competition proxy. Candidate supply, applications, and time-to-fill would be needed for a hiring difficulty estimate.
- Confidence is based on supporting postings. High starts at 30 with adequate coverage, Medium at 10, and thin or fallback skill evidence is Low. These thresholds reflect evidence coverage in the sample.
- The model can miss title synonyms, relevance details, or rare skills. It retries invalid batch responses once, then uses exact-title matching and a small skill dictionary. Run notes identify the fallback. The API client retries a short transient timeout or rate limit and records a longer outage in the brief.
- The memory checkpointer survives pauses within one Python process. Restarting the CLI or server clears its threads. Remotive data is cached for six hours per client, so long-lived sessions reuse the feed.

See the [example briefs](samples/), [one-page write-up](WRITEUP.md), [recorded walkthrough](https://github.com/yasmeen-086/talent-market-scout/releases/tag/walkthrough-v1), and [demo narration](DEMO.md).

Sources and implementation references include the [Remotive API and attribution terms](https://remotive.com/remote-jobs/api), [Adzuna API](https://developer.adzuna.com/activedocs), [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts), [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api).

## Host the remote-jobs demo

The Community Cloud entry point is `cloud_app.py`. It installs the root dependencies and starts a compact Qwen 2.5 model on the same Linux host. It downloads checksum-verified release assets on the first research request. No hosted inference credentials are needed. The hosted demo uses the [Himalayas remote jobs API](https://himalayas.app/docs/remote-jobs-api) for country-filtered search. It aims for 10 relevant postings by default, adjustable in Search options. Recommendations display the annual salary band and comparable posting count once five postings in the target currency qualify. For a remote country search, salary defaults to that country’s currency. Worldwide uses USD in the hosted demo. The optional salary-currency field overrides these defaults. The saved samples use Himalayas and record their capture date and resolved salary currency. The hosted runtime can process three analysis requests concurrently. The interface reports search, analysis, and broadening progress. Slow model requests use the documented fallback. The first download can add startup time.

Create a Streamlit Community Cloud app from `main`, select `cloud_app.py`, and choose Python 3.12 or newer. The original `app.py` entry point remains available for local use with either jobs provider. [Community Cloud deployment docs](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)
