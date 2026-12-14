"""Boundary models and the shared LangGraph state."""

from operator import add
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field

Source = Literal["adzuna", "remotive", "himalayas"]
Confidence = Literal["High", "Medium", "Low"]
Outlook = Literal["Favourable", "Competitive", "Hard to fill"]


class HiringRequest(BaseModel):
    role: str = Field(max_length=160)
    location: str = Field(max_length=160)
    country: str = Field(default="us", pattern=r"^[a-z]{2}$")
    seniority: Literal["any", "junior", "mid", "senior", "lead"] = "any"
    work_mode: Literal["any", "remote", "hybrid", "on-site"] = "any"
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    target: int = Field(default=40, ge=1, le=250)


class Question(BaseModel):
    field: Literal["role", "location"]
    prompt: str


class Clarification(BaseModel):
    question: str
    answer: str


class SearchPlan(BaseModel):
    aliases: list[str] = Field(max_length=5)


class Posting(BaseModel):
    id: str
    source: Source
    title: str
    employer: str
    location: str
    posted: str | None
    url: str | None
    description: str
    native_salary_low: float | None = None
    native_salary_high: float | None = None
    native_currency: str | None = None


class SkillMention(BaseModel):
    name: str = Field(max_length=50)
    quote: str = Field(min_length=1, max_length=160)


class PayMention(BaseModel):
    low: float = Field(gt=0)
    high: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period: Literal["hour", "year"]
    quote: str = Field(min_length=1, max_length=200)


class PostingAnalysis(BaseModel):
    id: str
    relevant: bool
    skills: list[SkillMention] = Field(max_length=12)
    pay: PayMention | None


class BatchAnalysis(BaseModel):
    items: list[PostingAnalysis]


class Insight(BaseModel):
    finding: str
    confidence: Confidence
    posting_count: int
    posting_ids: list[str]


class SalaryBand(BaseModel):
    currency: str
    period: Literal["year"] = "year"
    p25: float
    median: float
    p75: float


class Recommendations(BaseModel):
    job_title: str
    salary_band: SalaryBand | None
    lead_skills: list[str]


class Evidence(BaseModel):
    id: str
    title: str
    employer: str
    location: str
    posted: str | None
    url: str | None
    skills: list[str]
    pay_disclosed: bool
    annual_midpoint: float | None


class SearchAttempt(BaseModel):
    query: str
    location: str
    days: int
    page: int
    returned: int
    selected_by: Literal["default", "model"] = "default"
    error: str | None = None


class RunNotes(BaseModel):
    source: Source
    mode: Literal["live", "replay"]
    as_of: str
    model: str | None = None
    salary_currency: str | None = None
    request: HiringRequest
    clarification: list[Clarification]
    searches: list[SearchAttempt]
    postings_reviewed: int
    postings_analysed: int
    target: int
    broadening_rounds: int
    assumptions: list[str]


class MarketBrief(BaseModel):
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    hiring_outlook: Outlook
    outlook_reason: str
    run_notes: RunNotes
    evidence: list[Evidence]


class ScoutState(TypedDict, total=False):
    request: HiringRequest
    questions: list[Question]
    clarification: list[Clarification]
    plan: SearchPlan
    as_of: str
    round: int
    seen: dict[str, Posting]
    searches: list[SearchAttempt]
    pending: list[Posting]
    evidence: Annotated[list[Evidence], add]
    notes: Annotated[list[str], add]
    brief: MarketBrief
