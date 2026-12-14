# Sample runs

Both runs queried the live Himalayas jobs API on 14 December 2026 and used Qwen 2.5 3B Instruct through a local OpenAI-compatible endpoint. Each brief records the resolved salary currency, the search log, and links to the postings behind its findings. Live results vary as listings change.

| Path | Request | Result | Brief |
| --- | --- | --- | --- |
| Clear | Data Engineer · United States | 10 postings, 8 comparable USD salaries, and an annual salary band | [Markdown](clear-request/brief.md) · [JSON](clear-request/brief.json) |
| Ambiguous | Engineer · Remote, clarified to Data Engineer · United Kingdom | 10 postings, two recorded answers, and automatic GBP selection. One comparable disclosure was below the five-posting threshold. | [Markdown](ambiguous-request/brief.md) · [JSON](ambiguous-request/brief.json) |

Both runs report where skill analysis used the fallback. The salary figures come from the comparable pay evidence recorded for each posting.
