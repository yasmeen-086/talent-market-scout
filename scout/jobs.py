"""Public jobs API clients. Requests are bounded and credentials never enter graph state."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from threading import Lock
from time import sleep
from urllib.parse import urlsplit

import httpx
import pycountry

from .schema import HiringRequest, Posting, Source

CURRENCY = {
    "au": "AUD", "at": "EUR", "be": "EUR", "br": "BRL", "ca": "CAD",
    "ch": "CHF", "de": "EUR", "es": "EUR", "fr": "EUR", "gb": "GBP",
    "in": "INR", "it": "EUR", "mx": "MXN", "nl": "EUR", "nz": "NZD",
    "pl": "PLN", "sg": "SGD", "us": "USD", "za": "ZAR",
}
PAGE_SIZE = 50
MAX_RETRY_DELAY = 5
SENIORITY = {
    "junior": r"junior|jr|graduate|entry.level|associate",
    "mid": r"mid.level|intermediate",
    "senior": r"senior|sr|staff|principal",
    "lead": r"lead|principal|head",
}


class JobsUnavailable(Exception):
    pass


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def clean(value: object, limit: int = 250) -> str:
    parser = PlainText()
    parser.feed(str(value or "")[: limit * 5])
    return " ".join(" ".join(parser.parts).split())[:limit]


def terms(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def safe_url(value: object) -> str | None:
    if not isinstance(value, str) or not value or any(c in value for c in '<> "\t\n'):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    return value if parts.scheme == "https" and parts.hostname and not parts.username else None


def posting_date(value: object) -> str | None:
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, UTC).date().isoformat()
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def positive(value: object) -> float | None:
    try:
        amount = float(str(value))
        return amount if 0 < amount <= 50_000_000 else None
    except ValueError:
        return None


def title_matches(title: str, query: str) -> bool:
    def title_words(value: str) -> list[str]:
        normalized = re.sub(r"\bfullstack\b", "full stack", terms(value))
        if "full stack" in normalized:
            normalized = re.sub(r"\b(?:developer|engineer|engineering)\b", "engineer", normalized)
        return normalized.split()

    words = title_words(title)
    wanted = title_words(query)
    # Singular/plural variants are common across job titles.
    singular = {word.removesuffix("s") for word in words}
    return bool(wanted) and all(word.removesuffix("s") in singular for word in wanted)


def remote_title_matches(title: str, query: str) -> bool:
    phrase = terms(query)
    if re.search(r"\bfull ?stack\b", phrase):
        return title_matches(title, query)
    if not phrase:
        return False
    pattern = re.escape(phrase)
    if phrase.endswith(" engineer"):
        pattern += "(?:ing)?"
    return bool(re.search(rf"\b{pattern}\b", terms(title)))


def remote_country(location: str):
    name = terms(location)
    aliases = {"u s": "US", "u s a": "US", "u k": "GB", "uk": "GB"}
    if not name:
        return None
    try:
        return pycountry.countries.lookup(aliases.get(name, location.strip()))
    except LookupError:
        return None


def matches_seniority(posting: Posting, request: HiringRequest) -> bool:
    level = request.seniority
    return level == "any" or bool(re.search(rf"\b(?:{SENIORITY[level]})\b", posting.title, re.I))


@dataclass
class JobsClient:
    source: Source
    app_id: str = ""
    app_key: str = ""

    def __post_init__(self) -> None:
        # Remotive requests bulk-feed caching and at most four downloads per day.
        self._remotive_feed: list[dict] | None = None
        self._remotive_loaded_at: datetime | None = None
        self._remotive_error: str | None = None
        self._remotive_lock = Lock()

    def _get(self, url: str, params: dict | None = None) -> list[dict]:
        for attempt in range(2):
            try:
                response = httpx.get(url, params=params, timeout=12)
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt == 0:
                    sleep(1)
                    continue
                raise JobsUnavailable("Jobs API timed out or could not be reached.") from None
            except httpx.HTTPError:
                raise JobsUnavailable("Jobs API request failed.") from None
            status = response.status_code
            if status == 429 or status >= 500:
                header = response.headers.get("Retry-After")
                wait = int(header) if header and header.isdigit() else 1
                if attempt == 0 and wait <= MAX_RETRY_DELAY:
                    sleep(wait)
                    continue
            if status != 200:
                raise JobsUnavailable(f"Jobs API returned HTTP {status}.")
            try:
                payload = response.json()
                key = "results" if self.source == "adzuna" else "jobs"
                rows = payload[key]
                if not isinstance(rows, list):
                    raise TypeError
                return [row for row in rows if isinstance(row, dict)]
            except (ValueError, KeyError, TypeError):
                raise JobsUnavailable("Jobs API returned an unexpected payload.") from None
        raise JobsUnavailable("Jobs API retry budget spent.")

    def search(
        self, query: str, request: HiringRequest, days: int, page: int, as_of: date
    ) -> list[Posting]:
        if self.source == "remotive":
            return self._remotive(query, request, days, page, as_of)
        if self.source == "himalayas":
            return self._himalayas(query, request, days, page, as_of)
        return self._adzuna(query, request, days, page, as_of)

    def _adzuna(self, query, request, days, page, as_of) -> list[Posting]:
        if request.country not in CURRENCY:
            raise JobsUnavailable("The selected country is unsupported by this Adzuna client.")
        if not self.app_id or not self.app_key:
            raise JobsUnavailable("Set ADZUNA_APP_ID and ADZUNA_APP_KEY in .env.")
        rows = self._get(f"https://api.adzuna.com/v1/api/jobs/{request.country}/search/{page}", {
            "app_id": self.app_id, "app_key": self.app_key, "what": query,
            "where": request.location, "results_per_page": PAGE_SIZE,
            "max_days_old": days, "sort_by": "date",
        })
        output = []
        for row in rows:
            title = clean(row.get("title"))
            if not row.get("id") or not title:
                continue
            description = clean(row.get("description"), 1900)
            mode_patterns = {
                "remote": r"\b(?:fully remote|100% remote|remote position|work from anywhere)\b",
                "hybrid": r"\bhybrid\b",
                "on-site": r"\b(?:on.site|in.office|office.based)\b",
            }
            if request.work_mode in mode_patterns and not re.search(
                mode_patterns[request.work_mode], f"{title} {description}", re.I
            ):
                continue
            employer = row.get("company")
            location = row.get("location")
            actual = str(row.get("salary_is_predicted", "")).casefold() in {"0", "false"}
            posting = Posting(
                id=f"adzuna:{row['id']}", source="adzuna", title=title,
                employer=clean(employer.get("display_name")) if isinstance(employer, dict) else "",
                location=clean(location.get("display_name")) if isinstance(location, dict) else "",
                posted=posting_date(row.get("created")),
                url=safe_url(row.get("redirect_url")), description=description,
                native_salary_low=positive(row.get("salary_min")) if actual else None,
                native_salary_high=positive(row.get("salary_max")) if actual else None,
                native_currency=CURRENCY[request.country] if actual else None,
            )
            if matches_seniority(posting, request):
                output.append(posting)
        return output

    def _remote_feed(self) -> list[dict]:
        with self._remotive_lock:
            now = datetime.now(UTC)
            if self._remotive_loaded_at is None or (
                now - self._remotive_loaded_at
            ).total_seconds() >= 21600:
                self._remotive_loaded_at = now
                try:
                    self._remotive_feed = self._get("https://remotive.com/api/remote-jobs")
                    self._remotive_error = None
                except JobsUnavailable as exc:
                    self._remotive_error = str(exc)
            if self._remotive_error:
                raise JobsUnavailable(self._remotive_error)
            return self._remotive_feed or []

    def _remotive(self, query, request, days, page, as_of) -> list[Posting]:
        if request.work_mode not in {"any", "remote"}:
            raise JobsUnavailable("Remotive covers remote roles. Select Adzuna for local work modes.")
        rows = self._remote_feed()
        wanted = terms(request.location)
        output = []
        for row in rows:
            title = clean(row.get("title"))
            location = clean(row.get("candidate_required_location"))
            allowed = {terms(part) for part in re.split(r"[,;/|]", location)}
            allowed.add(terms(location))
            if "usa" in allowed:
                allowed.add("united states")
            if "uk" in allowed:
                allowed.add("united kingdom")
            if "worldwide" not in allowed and wanted not in allowed:
                continue
            if not row.get("id") or not title_matches(title, query):
                continue
            posted = posting_date(row.get("publication_date"))
            if posted is None or not 0 <= (as_of - date.fromisoformat(posted)).days <= days:
                continue
            salary = clean(row.get("salary"), 160)
            description = clean(row.get("description"), 1750)
            posting = Posting(
                id=f"remotive:{row['id']}", source="remotive", title=title,
                employer=clean(row.get("company_name")), location=location, posted=posted,
                url=safe_url(row.get("url")), description=f"Listed salary: {salary}\n{description}",
            )
            if matches_seniority(posting, request):
                output.append(posting)
        output.sort(key=lambda posting: (posting.posted or "", posting.id), reverse=True)
        offset = (page - 1) * PAGE_SIZE
        return output[offset:offset + PAGE_SIZE]


    def _himalayas(self, query, request, days, page, as_of) -> list[Posting]:
        if request.work_mode not in {"any", "remote"}:
            raise JobsUnavailable("Himalayas covers remote work.")
        params = {"q": query, "page": page, "ai_training": "hide"}
        country = remote_country(request.location)
        if terms(request.location) == "worldwide":
            params["worldwide"] = "true"
        elif country:
            params["country"] = country.alpha_2
        else:
            raise JobsUnavailable("Enter a candidate country or Worldwide for Himalayas.")
        rows = self._get("https://himalayas.app/jobs/api/search", params)
        postings = []
        for row in rows:
            title = clean(row.get("title"))
            guid = safe_url(row.get("guid"))
            published = posting_date(row.get("pubDate"))
            expires = posting_date(row.get("expiryDate"))
            if not guid or urlsplit(guid).hostname != "himalayas.app" or not remote_title_matches(title, request.role):
                continue
            if not published or not 0 <= (as_of - date.fromisoformat(published)).days <= days:
                continue
            if expires and date.fromisoformat(expires) < as_of:
                continue
            locations = row.get("locationRestrictions")
            if not isinstance(locations, list):
                continue
            # Keep the original country constraint even if the provider broadens its keyword search.
            if locations and (not country or not any(remote_country(str(part)) == country for part in locations)):
                continue
            currency = row.get("currency")
            period = row.get("salaryPeriod")
            factor = {"annual": 1, "hourly": 2080}.get(period) if isinstance(period, str) else None
            low, high = positive(row.get("minSalary")), positive(row.get("maxSalary"))
            if not factor or not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
                low = high = None
            candidate = Posting(
                id=f"himalayas:{urlsplit(guid).path.strip('/')}",
                source="himalayas",
                title=title,
                employer=clean(row.get("companyName")),
                location=", ".join(str(part) for part in locations) or "Worldwide",
                posted=published,
                url=guid,
                description=clean(row.get("description") or row.get("excerpt"), 1750),
                native_salary_low=low * factor if low and factor else None,
                native_salary_high=high * factor if high and factor else None,
                native_currency=currency if low or high else None,
            )
            if matches_seniority(candidate, request):
                postings.append(candidate)
        return postings
