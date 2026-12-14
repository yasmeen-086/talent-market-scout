from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from scout.analysis import get_evidence
from scout.graph import build_graph
from scout.jobs import JobsClient, JobsUnavailable, remote_title_matches
from scout.runtime import pending_questions, resume, start
from scout.schema import (
    BatchAnalysis, HiringRequest, PayMention, Posting, PostingAnalysis, SearchPlan, SkillMention,
)

TODAY = date(2026, 12, 12)


def posting(number=1, *, title="Data Engineer", description="Required: Postgres and PostgreSQL."):
    return Posting(
        id=f"remotive:{number}", source="remotive", title=title, employer=f"Employer {number}",
        location="Worldwide", posted="2026-12-10", url=None, description=description,
    )


class Feed:
    source = "remotive"

    def __init__(self, rows=(), *, broken=False):
        self.rows = list(rows)
        self.broken = broken
        self.calls = []

    def search(self, query, request, days, page, as_of):
        self.calls.append((query, days, page))
        if self.broken:
            raise JobsUnavailable("Jobs API returned HTTP 429.")
        if page == 2:
            return self.rows[50:100]
        if page == 3:
            return self.rows[100:150]
        return self.rows[:50]


class Model:
    def __init__(self):
        self.batches = []

    def bind_tools(self, tools, *, tool_choice):
        assert tools[0].name == tool_choice == "search_jobs"

        def invoke(messages):
            import json

            options = json.loads(messages[-1].content)
            title = options["allowed_titles"][-1]
            return SimpleNamespace(tool_calls=[
                {"name": "search_jobs", "args": {"title": "Unapproved occupation", "page": 12}},
                {"name": "search_jobs", "args": {"title": title, "page": 2}},
                {"name": "search_jobs", "args": {"title": title, "page": 3}},
            ])
        return SimpleNamespace(invoke=invoke)

    def with_structured_output(self, schema, **kwargs):
        import json

        def invoke(messages):
            if schema is SearchPlan:
                return SearchPlan(aliases=["Data Engineering Specialist"])
            assert schema is BatchAnalysis
            rows = json.loads(messages[-1].content)["postings"]
            self.batches.append(len(rows))
            return BatchAnalysis(items=[
                PostingAnalysis(id=row["id"], relevant="Data" in row["title"], skills=[
                    SkillMention(name="Postgres", quote="Postgres"),
                    SkillMention(name="PostgreSQL", quote="PostgreSQL"),
                    SkillMention(name="Kubernetes", quote="unsupported"),
                ], pay=None)
                for row in rows
            ])
        return SimpleNamespace(invoke=invoke)


def test_vague_answer_stays_paused_on_same_thread_then_recovers():
    feed = Feed([posting()])
    graph = build_graph(feed, Model(), as_of=TODAY)
    config, state = start(graph, HiringRequest(role="Engineer", location="Remote", target=1))
    assert [item["field"] for item in pending_questions(state)] == ["role", "location"]
    state = resume(graph, config, {"role": "something", "location": "near me"})
    assert pending_questions(state)
    assert not feed.calls
    # Resolve both fields in the next answer. A known ambiguous role remains incomplete.
    answers = {"role": "Data Engineer", "location": "Worldwide"}
    if not any(item["field"] == "role" for item in pending_questions(state)):
        pytest.fail("The vague role answer was accepted as specific.")
    state = resume(graph, config, answers)
    assert not pending_questions(state)
    assert state["brief"].run_notes.request.role == "Data Engineer"
    assert state["brief"].run_notes.postings_analysed == 1
    with pytest.raises(ValueError, match="no pending clarification"):
        resume(graph, config, answers)


def test_clear_path_broadens_twice_and_counts_skill_once():
    duplicate = posting(2).model_copy(update={"employer": "Employer 1"})
    feed = Feed([posting(), duplicate, posting(3, title="Mechanical Engineer")])
    graph = build_graph(feed, Model(), as_of=TODAY)
    _, state = start(graph, HiringRequest(role="Data Engineer", location="Worldwide", target=10))
    brief = state["brief"]
    assert not pending_questions(state)
    assert brief.run_notes.clarification == []
    assert brief.run_notes.postings_reviewed == 2
    assert brief.run_notes.postings_analysed == 1
    assert brief.run_notes.broadening_rounds == 2
    assert {days for _, days, _ in feed.calls} == {30, 60, 90}
    assert all(query != "Unapproved occupation" for query, _, _ in feed.calls)
    assert brief.evidence[0].skills == ["PostgreSQL"]
    assert {attempt.selected_by for attempt in brief.run_notes.searches} == {"default", "model"}


def test_parallel_batches_merge_over_two_hundred_candidates():
    class LargeFeed(Feed):
        def search(self, query, request, days, page, as_of):
            offset = (days - 30) // 30 * 150 + (page - 1) * 50
            return self.rows[offset:offset + 50]

    feed = LargeFeed(posting(number) for number in range(230))
    model = Model()
    graph = build_graph(feed, model, as_of=TODAY)
    _, state = start(graph, HiringRequest(role="Data Engineer", location="Worldwide", target=220))
    brief = state["brief"]
    assert brief.run_notes.postings_analysed == len(brief.evidence) == 230
    assert max(model.batches) <= 12
    assert sum(model.batches) == 230
    assert len({row.id for row in brief.evidence}) == 230


def test_api_outage_returns_low_confidence_report():
    feed = Feed(broken=True)
    graph = build_graph(feed, Model(), as_of=TODAY)
    _, state = start(graph, HiringRequest(role="Data Engineer", location="Worldwide"))
    brief = state["brief"]
    assert brief.run_notes.postings_analysed == 0
    assert brief.run_notes.broadening_rounds == 0
    assert brief.run_notes.searches[0].error == "Jobs API returned HTTP 429."
    assert brief.recommendations.salary_band is None
    assert all(item.confidence == "Low" for item in brief.insights)


def test_rate_limit_respects_long_retry_after(monkeypatch):
    calls = []

    def get(*args, **kwargs):
        calls.append(args)
        return httpx.Response(429, headers={"Retry-After": "90"})

    monkeypatch.setattr(httpx, "get", get)
    with pytest.raises(JobsUnavailable, match="HTTP 429"):
        JobsClient("remotive")._get("https://remotive.com/api/remote-jobs")
    assert len(calls) == 1


def test_salary_requires_literal_currency_and_period_and_annualises_hourly():
    quote = "Base salary USD 40 to USD 60 per hour."
    item = PostingAnalysis(id="remotive:1", relevant=True, skills=[], pay=PayMention(
        low=40, high=60, currency="USD", period="hour", quote=quote,
    ))
    row = posting(description=quote)
    assert get_evidence(row, item, "USD").annual_midpoint == 104_000
    assert get_evidence(row, item, "EUR").annual_midpoint is None
    forged = item.model_copy(update={"pay": item.pay.model_copy(update={"high": 600})})
    assert get_evidence(row, forged, "USD").annual_midpoint is None
    ambiguous = quote.replace("USD ", "$")
    unclear_item = item.model_copy(update={"pay": item.pay.model_copy(update={"quote": ambiguous})})
    evidence = get_evidence(posting(description=ambiguous), unclear_item, "USD")
    assert evidence.pay_disclosed and evidence.annual_midpoint is None
    mixed = quote.replace("to USD", "to CAD")
    mixed_item = item.model_copy(update={"pay": item.pay.model_copy(update={"quote": mixed})})
    assert get_evidence(posting(description=mixed), mixed_item, "USD").annual_midpoint is None


def test_adzuna_excludes_predictions_and_filters_work_mode(monkeypatch):
    client = JobsClient("adzuna", app_id="test-app", app_key="test-key")
    rows = [
        {
            "id": number, "title": title, "description": description,
            "company": {"display_name": "Example Employer"}, "location": {"display_name": "Boston"},
            "created": "2026-12-11T10:00:00Z", "redirect_url": "https://example.com/job",
            "salary_is_predicted": predicted, "salary_min": 100_000, "salary_max": 120_000,
        }
        for number, title, description, predicted in [
            (1, "Senior Data Engineer", "Fully remote", "0"),
            (2, "Senior Data Engineer", "Fully remote", "1"),
            (3, "Junior Data Engineer", "Fully remote", "0"),
            (4, "Senior Data Engineer", "On-site", "0"),
        ]
    ]
    monkeypatch.setattr(client, "_get", lambda url, params: rows)
    request = HiringRequest(role="Data Engineer", location="Boston", seniority="senior", work_mode="remote")
    actual, predicted = client.search("Data Engineer", request, 30, 1, TODAY)
    assert get_evidence(actual, None, "USD").annual_midpoint == 110_000
    assert not get_evidence(predicted, None, "USD").pay_disclosed


def test_invalid_batch_ids_retry_then_report_fallback():
    class MalformedModel(Model):
        calls = 0

        def with_structured_output(self, schema, **kwargs):
            if schema is SearchPlan:
                return super().with_structured_output(schema, **kwargs)

            def invoke(messages):
                self.calls += 1
                return BatchAnalysis(items=[])
            return SimpleNamespace(invoke=invoke)

    model = MalformedModel()
    graph = build_graph(Feed([posting()]), model, as_of=TODAY)
    _, state = start(graph, HiringRequest(role="Data Engineer", location="Worldwide", target=1))
    brief = state["brief"]
    assert model.calls == 2
    assert brief.run_notes.postings_analysed == 1
    assert any("Analysis fallback" in note for note in brief.run_notes.assumptions)


def test_himalayas_search_preserves_country_and_matches_full_stack_titles(monkeypatch):
    client = JobsClient("himalayas")
    calls = []
    example = {
        "title": "Staff Full Stack Software Engineer",
        "guid": "https://himalayas.app/companies/example/jobs/full-stack-engineer",
        "companyName": "Example",
        "locationRestrictions": ["United States"],
        "pubDate": "2026-12-10",
        "expiryDate": "2027-01-10",
        "description": "<p>Experience with React and Python.</p>",
        "minSalary": 100_000,
        "maxSalary": 120_000,
        "currency": "USD",
        "salaryPeriod": "annual",
    }

    def get(url, params):
        calls.append((url, params))
        return [
            example,
            {**example, "title": "Java Developer"},
            {**example, "locationRestrictions": ["Canada"]},
            {**example, "expiryDate": "2026-12-11"},
        ]

    monkeypatch.setattr(client, "_get", get)
    request = HiringRequest(role="Full-Stack Developer", location="United States", work_mode="remote")
    postings = client.search(request.role, request, 30, 1, TODAY)
    assert calls[0][1]["country"] == "US"
    assert len(postings) == 1
    assert postings[0].url == example["guid"]
    assert postings[0].native_salary_low == 100_000
    assert postings[0].native_salary_high == 120_000


def test_remote_title_match_excludes_keyword_only_collisions():
    assert remote_title_matches("Senior Data Engineer", "Data Engineer")
    assert remote_title_matches("Software Engineer, Data Engineering", "Data Engineer")
    assert not remote_title_matches("Principal Electrical Engineer (Data Center)", "Data Engineer")


@pytest.mark.parametrize("matching_currency", [4, 5])
def test_recommended_salary_band_requires_five_comparable_postings(matching_currency):
    from scout.presentation import markdown

    rows = [
        posting(index).model_copy(update={
            "native_salary_low": 80_000 + index * 10_000,
            "native_salary_high": 100_000 + index * 10_000,
            "native_currency": "USD" if index < matching_currency else "EUR",
        })
        for index in range(10)
    ]
    graph = build_graph(Feed(rows), Model(), as_of=TODAY, limit_to_target=True)
    _, state = start(graph, HiringRequest(role="Data Engineer", location="Worldwide", target=10))
    brief = state["brief"]
    report = markdown(brief)
    assert brief.run_notes.postings_analysed == 10
    if matching_currency == 5:
        pay = brief.recommendations.salary_band
        assert (pay.p25, pay.median, pay.p75) == (100_000, 110_000, 120_000)
        assert "Based on 5 comparable postings." in report
    else:
        assert brief.recommendations.salary_band is None
        assert "4 comparable USD disclosures. The recommendation requires at least 5." in report


@pytest.mark.parametrize(
    ("location", "source", "country", "override", "expected"),
    [
        ("United Kingdom", "himalayas", "us", None, "GBP"),
        ("Germany", "himalayas", "us", None, "EUR"),
        ("India", "himalayas", "us", None, "INR"),
        ("Brazil", "himalayas", "us", None, "BRL"),
        ("Japan", "himalayas", "us", None, "JPY"),
        ("United Kingdom", "himalayas", "us", "USD", "USD"),
        ("Worldwide", "himalayas", "ca", None, "CAD"),
        ("London", "adzuna", "gb", None, "GBP"),
    ],
)
def test_currency_defaults_and_overrides(location, source, country, override, expected):
    from scout.analysis import output_currency

    request = HiringRequest(role="Data Engineer", location=location, country=country, currency=override)
    assert output_currency(request, source) == expected


def test_clarified_country_controls_which_salaries_reach_the_band():
    class UKFeed(Feed):
        source = "himalayas"

    rows = [
        posting(i).model_copy(update={
            "source": "himalayas", "native_salary_low": 60_000 + i * 1_000,
            "native_salary_high": 70_000 + i * 1_000,
            "native_currency": "GBP" if i < 5 else "USD",
        })
        for i in range(6)
    ]
    graph = build_graph(UKFeed(rows), Model(), as_of=TODAY)
    config, state = start(graph, HiringRequest(role="Engineer", location="Remote", target=6))
    assert len(pending_questions(state)) == 2
    state = resume(graph, config, {"role": "Data Engineer", "location": "United Kingdom"})
    brief = state["brief"]
    assert brief.run_notes.salary_currency == "GBP"
    assert brief.recommendations.salary_band.currency == "GBP"
    assert sum(row.annual_midpoint is not None for row in brief.evidence) == 5


def test_progress_reports_search_and_analysis_after_same_thread_resume():
    events = []
    feed = Feed([posting(1), posting(2)])
    graph = build_graph(feed, Model(), as_of=TODAY, batch_size=1)
    config, state = start(
        graph, HiringRequest(role="Engineer", location="Remote", target=2),
        on_progress=events.append,
    )
    assert len(pending_questions(state)) == 2
    assert not events and not feed.calls
    state = resume(
        graph, config, {"role": "Data Engineer", "location": "Worldwide"}, on_progress=events.append,
    )
    assert state["brief"].run_notes.postings_analysed == 2
    assert "Searching the jobs API…" in events
    assert "Analysing 2 new postings for skills and pay…" in events
    assert "Analysing 2 postings · 2 batches complete" in events
    assert events[-1] == "Preparing your market brief…"
