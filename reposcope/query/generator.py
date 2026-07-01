from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from reposcope.profile import CompanyProfile

# Common indicators of secret-bearing files/strings, used to narrow code search to
# results that are plausibly leaked credentials rather than every file mentioning the company.
SECRET_KEYWORDS: list[str] = [
    "password",
    "secret",
    "api_key",
    "apikey",
    "token",
    "BEGIN PRIVATE KEY",
    "aws_secret_access_key",
    "DATABASE_URL",
]

# Direct lookups (org/user repo listing) use each provider's general-purpose API budget,
# not the much tighter search budget, so they get a generous cap independent of max_search_queries.
_MAX_DIRECT_LOOKUPS = 200


@dataclass
class DirectLookup:
    kind: Literal["org_repos", "user_repos"]
    value: str


@dataclass
class SearchIntent:
    """A provider-agnostic search signal: 'look for this term (optionally combined with
    this leak-indicator keyword) as this kind of search'. Each provider renders its own
    native query syntax from this - see SourceProvider.render_query()."""

    kind: Literal["code", "repositories", "users"]
    term: str
    keyword: str | None
    priority: int


@dataclass
class QueryPlan:
    direct: list[DirectLookup] = field(default_factory=list)
    search: list[SearchIntent] = field(default_factory=list)


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def dedup_and_cap_intents(intents: list[SearchIntent], max_count: int) -> list[SearchIntent]:
    """Dedup by (kind, term, keyword) preserving order, then cap to max_count. Used both to
    build the rule-based plan and to merge AI-suggested intents into it under the same budget."""
    seen: set[tuple[str, str, str | None]] = set()
    capped: list[SearchIntent] = []
    for intent in intents:
        if len(capped) >= max_count:
            break
        key = (intent.kind, intent.term, intent.keyword)
        if key in seen:
            continue
        seen.add(key)
        capped.append(intent)
    return capped


def generate_query_plan(profile: CompanyProfile, provider: str, max_search_queries: int = 20) -> QueryPlan:
    """Build a provider-scoped query plan from a company profile.

    Search intents are provider-agnostic (a term + optional keyword) and ranked by
    expected signal, then capped at max_search_queries since search APIs share one
    rate-limit bucket. Direct lookups (known orgs for this specific provider, employee
    usernames) use each provider's general API budget and aren't capped the same way.
    """
    plan = QueryPlan()

    known_orgs: list[str] = getattr(profile.known_orgs, provider, [])
    for org in _dedup(known_orgs)[:_MAX_DIRECT_LOOKUPS]:
        plan.direct.append(DirectLookup(kind="org_repos", value=org))

    employee_usernames = _dedup([u for emp in profile.employees for u in emp.usernames])
    for username in employee_usernames[:_MAX_DIRECT_LOOKUPS]:
        plan.direct.append(DirectLookup(kind="user_repos", value=username))

    ranked: list[SearchIntent] = []

    # Priority 0: exact employee-email hits in code - specific, low false-positive rate.
    emails = _dedup([e for emp in profile.employees for e in emp.emails])
    for email in emails:
        ranked.append(SearchIntent(kind="code", term=email, keyword=None, priority=0))

    domains = _dedup(profile.domains)
    for domain in domains:
        for keyword in SECRET_KEYWORDS:
            ranked.append(SearchIntent(kind="code", term=domain, keyword=keyword, priority=1))

    brand_terms = _dedup(profile.brands + profile.aliases)
    for term in brand_terms:
        for keyword in SECRET_KEYWORDS:
            ranked.append(SearchIntent(kind="code", term=term, keyword=keyword, priority=2))

    if profile.name:
        for keyword in SECRET_KEYWORDS:
            ranked.append(SearchIntent(kind="code", term=profile.name, keyword=keyword, priority=3))

    for term in _dedup([profile.name, *profile.aliases, *profile.brands]):
        ranked.append(SearchIntent(kind="repositories", term=term, keyword=None, priority=4))

    for domain in domains:
        ranked.append(SearchIntent(kind="users", term=domain, keyword=None, priority=5))

    ranked.sort(key=lambda q: q.priority)
    plan.search = dedup_and_cap_intents(ranked, max_search_queries)
    return plan
