# Talent Market Scout · Architecture

## How a request becomes a brief

```mermaid
flowchart LR
    Intake(["Hiring request"]) --> Clear{"Enough detail?"}
    Clear -->|No| Ask["Ask user<br/>Save thread"]
    Ask -->|Resume with answers| Clear
    Clear -->|Yes| Search["Plan search<br/>Fetch and deduplicate"]
    Search --> Check["Analyse new postings<br/>Merge evidence by ID"]
    Check --> Enough{"Enough relevant<br/>postings?"}
    Enough -->|Below target, retry available| Broaden["Widen the search<br/>30 → 60 → 90 days"]
    Broaden --> Search
    Enough -->|Target met or stop rule| Brief(["Market brief<br/>Markdown + JSON"])

    classDef decision fill:#fff3d6,stroke:#9a6200,color:#422b00;
    classDef pause fill:#f2eaff,stroke:#7746a3,color:#301747;
    classDef result fill:#ddf4eb,stroke:#29705a,color:#123d31;
    class Clear,Enough decision;
    class Ask pause;
    class Brief result;
```

**What actually happened.** `Engineer / Remote` paused before any API search. When the run received `Data Engineer / United Kingdom`, `Command(resume=...)` continued the original `thread_id` saved by `interrupt()`. The graph recorded both answers, found 10 postings, and used GBP for salary analysis. Only one had comparable GBP pay, so the brief withheld a salary band. [UK sample and search log](samples/ambiguous-request/brief.md)

## Three implementation choices

| Choice | Why it matters |
| --- | --- |
| **Checkpoint the request and answers** | The typed state keeps the request, clarification transcript, search plan, evidence, and final brief together. After resuming, the graph checks the updated request before searching. |
| **Give the model a bounded search tool** | The model proposes title variants and selects complementary jobs API calls. The graph checks the allowed titles and pages, removes duplicate postings, and widens the date window at most twice. If the API is still unavailable after its retry, the brief keeps any evidence already collected. |
| **Compute the numbers in Python** | LangGraph `Send` runs small batches for relevance and evidence extraction. Python merges the results and computes counts and pay quartiles. One Pydantic brief generates both exports. The U.S. example shows the middle 50% of eight comparable annual pay midpoints. |

[Graph code](scout/graph.py) · [Typed state and brief](scout/schema.py) · [U.S. salary example](samples/clear-request/brief.md)

## Where it can fail and what I’d test next

The public feed samples ads, so I treat the outlook as a signal of advertised demand. When model extraction fails, exact-title matching and a short skills dictionary keep the run moving. The brief flags the fallback because it can miss skills. I’d next label a small set of postings by hand to measure missed matches, incorrect skills, and salary-record exclusions.
