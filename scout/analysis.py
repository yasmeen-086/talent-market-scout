"""Validate model evidence and compute all report statistics in application code."""

import re
from collections import Counter
from datetime import date
from statistics import median, quantiles

from babel.numbers import get_territory_currencies

from .jobs import CURRENCY, remote_country, terms, title_matches
from .schema import (
    Evidence, HiringRequest, Insight, MarketBrief, Posting, PostingAnalysis, Recommendations,
    RunNotes, SalaryBand, ScoutState, Source,
)

MIN_PAY_DISCLOSURES = 5

SKILL_NAMES = {
    "PostgreSQL": ("postgresql", "postgres"),
    "JavaScript": ("javascript", "js"),
    "TypeScript": ("typescript",),
    "Node.js": ("node.js", "nodejs"),
    "React": ("react", "react.js", "reactjs"),
    "Python": ("python",),
    "Ruby on Rails": ("ruby on rails", "rails"),
    "SQL": ("sql",),
    "AWS": ("aws", "amazon web services"),
    "Google Cloud": ("google cloud platform", "google cloud", "gcp"),
    "Kubernetes": ("kubernetes", "k8s"),
    "Docker": ("docker",),
    "Microsoft Excel": ("microsoft excel", "excel"),
    "Power BI": ("power bi", "powerbi"),
    "Looker": ("looker",),
    "Tableau": ("tableau",),
    "Terraform": ("terraform",),
    "Git": ("git",),
    "Spark": ("apache spark", "pyspark", "spark"),
    "Airflow": ("apache airflow", "airflow"),
    "Linux": ("linux",),
    "Technical writing": ("technical writing",),
    "Copywriting": ("copywriting",),
    "Editing": ("editing", "copyediting", "copy editing"),
    "Proofreading": ("proofreading",),
    "SEO": ("search engine optimization", "seo"),
    "Customer service": ("customer service",),
}
ALIASES = {alias: name for name, names in SKILL_NAMES.items() for alias in names}
PAY_TOKEN = re.compile(r"(?:[$€£₹]|\b(?:USD|EUR|GBP|INR|CAD|AUD)\s*)?\s*(\d[\d,]*(?:\.\d+)?)\s*([kK])?", re.I)
MONEY = re.compile(
    r"(?:[$€£₹]|\b(?:USD|EUR|GBP|INR|CAD|AUD)\s+)\s*\d|"
    r"\b\d[\d,.]*[kK]?\s*(?:USD|EUR|GBP|INR|CAD|AUD)\b", re.I,
)
PERIOD = {
    "hour": r"\b(?:hourly|per hour|an hour)\b|/\s*(?:h|hr|hour)\b",
    "year": r"\b(?:annual(?:ly)?|per (?:year|annum)|a year|yearly)\b|/\s*(?:yr|year)\b",
}
CURRENCY_MARKERS = {
    "USD": r"\bUSD\b|US\s*\$",
    "GBP": r"\bGBP\b|£",
    "EUR": r"\bEUR\b|€",
    "INR": r"\bINR\b|₹",
    "CAD": r"\bCAD\b|CA\s*\$|C\$",
    "AUD": r"\bAUD\b|AU\s*\$|A\$",
}


def contains_phrase(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I))


def pay_from_evidence(posting: Posting, item: PostingAnalysis | None, target_currency: str):
    if posting.native_salary_low or posting.native_salary_high:
        low = posting.native_salary_low or posting.native_salary_high
        high = posting.native_salary_high or posting.native_salary_low
        if low <= high and posting.native_currency == target_currency:
            return True, (low + high) / 2
        return True, None

    # Label obvious disclosed base pay even when period/currency cannot be normalised.
    lines = [
        sentence for sentence in re.split(r"\n|(?<=[.!?])\s", posting.description)
        if MONEY.search(sentence)
        and re.search(r"\b(?:base pay|base salary|compensation|salary|per hour|hourly)\b", sentence, re.I)
        and not re.search(r"\b(?:ote|bonus|equity|commission|stipend|budget|benefits)\b", sentence, re.I)
    ]
    pay = item.pay if item else None
    if not pay or pay.quote.casefold() not in posting.description.casefold():
        return bool(lines), None
    quote = pay.quote
    if (
        pay.high < pay.low
        or pay.high > 50_000_000
        or not MONEY.search(quote)
        or re.search(r"\b(?:ote|bonus|equity|commission|stipend|budget|benefits)\b", quote, re.I)
        or not re.search(PERIOD[pay.period], quote, re.I)
    ):
        return bool(lines), None
    numbers = {
        float(value.replace(",", "")) * (1000 if suffix else 1)
        for value, suffix in PAY_TOKEN.findall(quote)
        if "," not in value or re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", value)
    }
    if not {pay.low, pay.high} <= numbers:
        return bool(lines), None
    currencies = {
        code for code in set(CURRENCY.values()) | {pay.currency}
        if re.search(CURRENCY_MARKERS.get(code, rf"\b{code}\b"), quote, re.I)
    }
    periods = {period for period, pattern in PERIOD.items() if re.search(pattern, quote, re.I)}
    if len(currencies) > 1 or len(periods) > 1:
        return True, None
    # Adzuna is scoped to one country. A bare dollar sign in a remote feed is ambiguous.
    domestic_dollar = (
        posting.source == "adzuna" and pay.currency == target_currency
        and pay.currency in {"USD", "CAD", "AUD", "NZD", "SGD"} and "$" in quote
        and not currencies
    )
    if not (pay.currency in currencies or domestic_dollar) or pay.currency != target_currency:
        return True, None
    annual = (pay.low + pay.high) / 2 * (2080 if pay.period == "hour" else 1)
    return True, annual


def get_evidence(posting: Posting, item: PostingAnalysis | None, currency: str) -> Evidence:
    names = set()
    if item is None:
        # A small vocabulary gives an explicitly disclosed fallback when the model is unavailable.
        names = {
            name for name, aliases in SKILL_NAMES.items()
            if any(contains_phrase(posting.description, alias) for alias in aliases)
        }
    else:
        for skill in item.skills:
            raw_name = skill.name.strip()
            name = ALIASES.get(raw_name.casefold(), raw_name)
            aliases = SKILL_NAMES.get(name, (name,))
            if (
                name and skill.quote.casefold() in posting.description.casefold()
                and any(contains_phrase(skill.quote, alias) for alias in aliases)
            ):
                names.add(name)
    disclosed, annual = pay_from_evidence(posting, item, currency)
    return Evidence(
        id=posting.id, title=posting.title, employer=posting.employer,
        location=posting.location, posted=posting.posted, url=posting.url,
        skills=sorted(names, key=str.casefold), pay_disclosed=disclosed,
        annual_midpoint=round(annual, 2) if annual is not None else None,
    )


def output_currency(request: HiringRequest, source: Source) -> str:
    if request.currency:
        return request.currency
    country = remote_country(request.location) if source != "adzuna" else None
    territory = country.alpha_2 if country else request.country.upper()
    return next(iter(get_territory_currencies(territory)), "USD")


def show_money(value: float, currency: str) -> str:
    return f"{currency} {value:,.0f}"


def postings_label(count: int) -> str:
    return "posting" if count == 1 else "postings"


def make_brief(state: ScoutState, source, mode, as_of: date, model_name: str | None) -> MarketBrief:
    request = state["request"]
    evidence = state.get("evidence", [])
    size = len(evidence)
    ids = [row.id for row in evidence]
    by_skill: dict[str, list[str]] = {}
    by_employer: dict[str, list[str]] = {}
    display_names = {}
    recent, dated, reported_pay, usable_pay, salaries = [], [], [], [], []
    for row in evidence:
        if row.posted:
            dated.append(row.id)
            if 0 <= (as_of - date.fromisoformat(row.posted)).days <= 14:
                recent.append(row.id)
        if row.employer and terms(row.employer) not in {"confidential", "unknown", "n a"}:
            employer = terms(row.employer)
            display_names.setdefault(employer, row.employer)
            by_employer.setdefault(employer, []).append(row.id)
        for skill in {skill.casefold() for skill in row.skills}:
            display_names.setdefault(skill, next(value for value in row.skills if value.casefold() == skill))
            by_skill.setdefault(skill, []).append(row.id)
        if row.pay_disclosed:
            reported_pay.append(row.id)
        if row.annual_midpoint is not None:
            usable_pay.append(row.id)
            salaries.append(row.annual_midpoint)

    notes = list(dict.fromkeys(state.get("notes", [])))
    degraded = any("fallback" in note.casefold() for note in notes)
    insights = []

    def insight(text, supporting_ids, *, partial=False, cap=False):
        count = len(supporting_ids)
        confidence = "Low"
        if count >= 30 and not partial and not cap:
            confidence = "High"
        elif count >= 10 and not cap:
            confidence = "Medium"
        insights.append(Insight(finding=text, confidence=confidence, posting_count=count, posting_ids=supporting_ids))

    window = [30, 60, 90][state["round"]]
    insight(f"Found {size} unique relevant {postings_label(size)} in the {source.title()} sample using a "
            f"search window up to {window} days.", ids, partial=size < request.target)
    if dated:
        insight(f"{len(recent)} of {len(dated)} dated {postings_label(len(dated))} appeared in the past 14 days.",
                dated, partial=len(dated) < size)
    for employer, supporters in sorted(by_employer.items(), key=lambda item: (-len(item[1]), item[0]))[:3]:
        insight(f"{display_names[employer]} appeared on {len(supporters)} {postings_label(len(supporters))}.", supporters)
    if size:
        insight(f"{len(reported_pay)} of {size} {postings_label(size)} ({len(reported_pay) / size:.0%}) disclosed "
                "identifiable pay.", ids, partial=not bool(usable_pay))
    currency = output_currency(request, source)
    band = None
    if len(salaries) >= 2:
        p25, _, p75 = quantiles(salaries, n=4, method="inclusive")
        band = SalaryBand(currency=currency, p25=round(p25, 2), median=round(median(salaries), 2), p75=round(p75, 2))
        insight(f"The median annual pay midpoint was {show_money(band.median, currency)}. "
                f"The middle 50% ran from {show_money(band.p25, currency)} to "
                f"{show_money(band.p75, currency)}.", usable_pay, partial=len(salaries) / size < 0.5)
    else:
        pay_count = "No postings" if not salaries else "One posting"
        insight(f"{pay_count} supplied comparable annualised pay in {currency}.", usable_pay)

    lead_skills = []
    for skill, supporters in sorted(by_skill.items(), key=lambda item: (-len(item[1]), item[0]))[:5]:
        name = display_names[skill]
        insight(f"{name} appeared on {len(supporters)} of {size} relevant {postings_label(size)}.",
                supporters, cap=degraded)
        if len(supporters) >= 2:
            lead_skills.append(name)
    distinct = len(by_employer)
    if size >= 50 and distinct >= 25 and len(recent) >= 25:
        outlook = "Hard to fill"
        reason = f"{len(recent)} recent postings and {distinct} employers point to strong competition for attention."
    elif size >= 25 and len(dated) >= 20 and len(recent) / len(dated) <= 0.2:
        outlook = "Favourable"
        reason = f"Only {len(recent)} of {len(dated)} dated postings are recent, suggesting lower immediate ad competition."
    else:
        outlook = "Competitive"
        reason = (
            f"{distinct} employers appear in the sample, a signal of competing hiring demand."
            if size >= 25 else "Provisional planning label because the posting sample is too thin to rate hiring difficulty."
        )

    title_by_count = Counter(row.title for row in evidence if title_matches(row.title, request.role))
    suggested_title = request.role
    if title_by_count and title_by_count.most_common(1)[0][1] >= 2:
        suggested_title = title_by_count.most_common(1)[0][0]

    if size < request.target:
        notes.append(f"Collected {size} of the {request.target} target postings. Treat this sample as directional.")
    if source in {"remotive", "himalayas"}:
        notes.append(f"{source.title()} covers remote roles. The sample includes postings open worldwide or listing the requested location.")
    notes.extend([
        "Posting volume describes the fetched sample. It cannot estimate the total market or candidate supply.",
        "The outlook is a demand-side ad competition proxy. It omits candidate supply and time-to-fill.",
        "Hourly rates use 2,080 hours per year. Mixed, ambiguous and unsupported currencies are excluded without FX conversion.",
        "Confidence reflects evidence coverage and sample size. Thirty supporting postings can qualify for High and ten for Medium.",
    ])
    context = f"{request.role} · {request.location}"
    employer_unit = "employer" if distinct == 1 else "employers"
    recommended_band = band if len(salaries) >= MIN_PAY_DISCLOSURES else None
    summary = (
        f"The {source.title()} search found {size} relevant {postings_label(size)} for {context}, representing "
        f"{distinct} identifiable {employer_unit}. "
        + (f"{len(salaries)} postings supplied comparable pay in {currency}."
           if recommended_band else "Pay evidence is too thin to recommend a salary band from this sample.")
    )
    return MarketBrief(
        summary=summary, insights=insights,
        recommendations=Recommendations(
            job_title=suggested_title, salary_band=recommended_band, lead_skills=lead_skills,
        ),
        hiring_outlook=outlook, outlook_reason=reason,
        run_notes=RunNotes(
            source=source, mode=mode, as_of=as_of.isoformat(), model=model_name, request=request,
            salary_currency=currency,
            clarification=state.get("clarification", []), searches=state.get("searches", []),
            postings_reviewed=len(state["seen"]), postings_analysed=size, target=request.target,
            broadening_rounds=state["round"], assumptions=notes,
        ),
        evidence=evidence,
    )
