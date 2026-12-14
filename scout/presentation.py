"""Readable Markdown and JSON serialised from the same validated brief."""

from pathlib import Path

from .analysis import show_money
from .schema import MarketBrief


def markdown(brief: MarketBrief) -> str:
    notes = brief.run_notes
    request = notes.request
    lines = [
        f"# {request.role} · {request.location}", "", brief.summary,
        "", "## Findings", "",
    ]
    for insight in brief.insights:
        unit = "posting" if insight.posting_count == 1 else "postings"
        ids = f" · {', '.join(insight.posting_ids[:6])}" if insight.posting_ids else ""
        if len(insight.posting_ids) > 6:
            ids += " and more (full IDs in JSON)"
        lines.append(f"- **{insight.confidence} · {insight.posting_count} {unit}** {insight.finding}{ids}")
    rec = brief.recommendations
    lines.extend(["", "## Recommendations", "", f"- **Job title** {rec.job_title}"])
    if rec.salary_band:
        pay = rec.salary_band
        lines.append(f"- **Annual pay band** {show_money(pay.p25, pay.currency)}–{show_money(pay.p75, pay.currency)} "
                     f"(median {show_money(pay.median, pay.currency)})")
    else:
        lines.append("- **Pay band** Insufficient comparable disclosures.")
    skills = ", ".join(rec.lead_skills) if rec.lead_skills else "No skill had enough supporting postings."
    lines.extend([
        f"- **Skills to lead with** {skills}", "", "## Hiring outlook", "",
        f"**{brief.hiring_outlook}** · {brief.outlook_reason}",
        "", "## Run notes", "",
        f"- {notes.source.title()} · {notes.mode} · {notes.as_of}",
        f"- Reviewed {notes.postings_reviewed}; analysed {notes.postings_analysed}; "
        f"target {notes.target}; broadening rounds {notes.broadening_rounds}.",
    ])
    if notes.model:
        lines.append(f"- Configured model: {notes.model}")
    if notes.clarification:
        for pair in notes.clarification:
            lines.append(f"- **Asked** {pair.question} **Answer** {pair.answer or '(empty)'}")
    else:
        lines.append("- The agent had enough information to begin without questions.")
    for note in notes.assumptions:
        lines.append(f"- {note}")
    lines.extend(["", "### Search log", ""])
    for attempt in notes.searches:
        result = attempt.error or f"{attempt.returned} candidates returned"
        lines.append(f"- {attempt.query} · {attempt.location} · {attempt.days} days · page {attempt.page} · {attempt.selected_by} query · {result}")
    lines.extend(["", "### Source postings", ""])
    if not brief.evidence:
        lines.append("No relevant postings were available.")
    for row in brief.evidence:
        link = f"[{row.id}](<{row.url}>)" if row.url else row.id
        lines.append(f"- {link} · {row.title} · {row.employer or 'Unknown employer'} · "
                     f"{row.location or 'Location unavailable'} · {row.posted or 'Date unavailable'}")
    if notes.source == "himalayas":
        lines.extend(["", "Source data from [Himalayas](https://himalayas.app/jobs)."])
    elif notes.source == "remotive":
        lines.extend(["", "Source data from [Remotive](https://remotive.com/remote-jobs)."])
    return "\n".join(lines) + "\n"


def save_brief(brief: MarketBrief, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    (target / "brief.json").write_text(brief.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (target / "brief.md").write_text(markdown(brief), encoding="utf-8")
