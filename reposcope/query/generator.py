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

# Direct lookups (org/user repo listing) use GitHub's Core API budget, not the much
# tighter Search API budget, so they get a generous cap independent of max_search_queries.
_MAX_DIRECT_LOOKUPS = 200


@dataclass
class DirectLookup:
    kind: Literal["org_repos", "user_repos"]
    value: str


@dataclass
class SearchQuery:
    kind: Literal["code", "repositories", "users"]
    query: str
    priority: int


@dataclass
class GithubQueryPlan:
    direct: list[DirectLookup] = field(default_factory=list)
    search: list[SearchQuery] = field(default_factory=list)


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def generate_github_queries(profile: CompanyProfile, max_search_queries: int = 20) -> GithubQueryPlan:
    """Build a GitHub query plan from a company profile.

    Search-API-bound queries (code/repositories/users) share one rate-limit bucket, so
    they are ranked by expected signal and capped at max_search_queries. Direct lookups
    (known orgs, employee usernames) use the separate Core API budget and aren't capped
    the same way.
    """
    plan = GithubQueryPlan()

    for org in _dedup(profile.known_orgs.github)[:_MAX_DIRECT_LOOKUPS]:
        plan.direct.append(DirectLookup(kind="org_repos", value=org))

    employee_usernames = _dedup([u for emp in profile.employees for u in emp.usernames])
    for username in employee_usernames[:_MAX_DIRECT_LOOKUPS]:
        plan.direct.append(DirectLookup(kind="user_repos", value=username))

    ranked: list[SearchQuery] = []

    # Priority 0: exact employee-email hits in code - specific, low false-positive rate.
    emails = _dedup([e for emp in profile.employees for e in emp.emails])
    for email in emails:
        ranked.append(SearchQuery(kind="code", query=f'"{email}"', priority=0))

    domains = _dedup(profile.domains)
    for domain in domains:
        for keyword in SECRET_KEYWORDS:
            ranked.append(SearchQuery(kind="code", query=f'"{domain}" {keyword}', priority=1))

    brand_terms = _dedup(profile.brands + profile.aliases)
    for term in brand_terms:
        for keyword in SECRET_KEYWORDS:
            ranked.append(SearchQuery(kind="code", query=f'"{term}" {keyword}', priority=2))

    if profile.name:
        for keyword in SECRET_KEYWORDS:
            ranked.append(SearchQuery(kind="code", query=f'"{profile.name}" {keyword}', priority=3))

    for term in _dedup([profile.name, *profile.aliases, *profile.brands]):
        ranked.append(SearchQuery(kind="repositories", query=f'"{term}" in:name,description,readme', priority=4))

    for domain in domains:
        ranked.append(SearchQuery(kind="users", query=f'"{domain}" in:bio', priority=5))

    ranked.sort(key=lambda q: q.priority)

    seen: set[tuple[str, str]] = set()
    capped: list[SearchQuery] = []
    for query in ranked:
        key = (query.kind, query.query)
        if key in seen:
            continue
        seen.add(key)
        capped.append(query)
        if len(capped) >= max_search_queries:
            break

    plan.search = capped
    return plan
