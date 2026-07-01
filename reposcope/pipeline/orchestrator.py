from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from reposcope.config import Settings
from reposcope.pipeline.diff import ScanDiff, compute_scan_diff
from reposcope.profile import CompanyProfile
from reposcope.providers.base import Candidate
from reposcope.providers.github import GitHubProvider
from reposcope.query.generator import generate_github_queries
from reposcope.ratelimit.sql_state_store import SqlTokenStateStore
from reposcope.storage.query_cache import get_cached_candidates, set_cached_candidates
from reposcope.storage.repository import create_scan_run, finish_scan_run, upsert_candidate

logger = logging.getLogger(__name__)


@dataclass
class ScanSummary:
    scan_run_id: int
    queries_run: int
    cache_hits: int
    candidates_found: int
    new_candidates: int
    diff: ScanDiff


def run_github_scan(
    profile: CompanyProfile,
    settings: Settings,
    session: Session,
    *,
    max_search_queries: int = 20,
    cache_ttl_seconds: int | None = None,
    provider: GitHubProvider | None = None,
) -> ScanSummary:
    plan = generate_github_queries(profile, max_search_queries=max_search_queries)
    run = create_scan_run(session, profile.name)
    ttl = settings.cache_ttl_seconds if cache_ttl_seconds is None else cache_ttl_seconds

    owns_provider = provider is None
    provider = provider or GitHubProvider(tokens=settings.github_token_pool, state_store=SqlTokenStateStore(session))

    stats = {"queries_run": 0, "cache_hits": 0, "total": 0, "new": 0}

    def _execute(cache_key: str, label: str, fetch) -> list[Candidate]:
        cached = get_cached_candidates(session, provider.name, cache_key, ttl)
        if cached is not None:
            stats["cache_hits"] += 1
            candidates = cached
            cache_note = " [cached]"
        else:
            candidates = fetch()
            set_cached_candidates(session, provider.name, cache_key, candidates)
            cache_note = ""

        stats["queries_run"] += 1
        new_here = 0
        for dto in candidates:
            _, is_new = upsert_candidate(session, run, dto)
            stats["total"] += 1
            stats["new"] += int(is_new)
            new_here += int(is_new)
        logger.info("%s%s -> %d result(s) (%d new)", label, cache_note, len(candidates), new_here)
        return candidates

    try:
        for lookup in plan.direct:
            fetch = (
                (lambda org=lookup.value: provider.list_org_repos(org))
                if lookup.kind == "org_repos"
                else (lambda user=lookup.value: provider.list_user_repos(user))
            )
            _execute(f"{lookup.kind}:{lookup.value}", f"[direct] {lookup.kind}: {lookup.value}", fetch)

        for query in plan.search:
            if query.kind == "code":
                fetch = lambda q=query.query: provider.search_code(q)  # noqa: E731
            elif query.kind == "repositories":
                fetch = lambda q=query.query: provider.search_repositories(q)  # noqa: E731
            else:
                fetch = lambda q=query.query: provider.search_users(q)  # noqa: E731
            _execute(f"{query.kind}:{query.query}", f"[search:{query.kind}] {query.query}", fetch)
    finally:
        if owns_provider:
            provider.close()

    finish_scan_run(session, run, queries_run=stats["queries_run"])
    diff = compute_scan_diff(session, run)
    return ScanSummary(
        scan_run_id=run.id,
        queries_run=stats["queries_run"],
        cache_hits=stats["cache_hits"],
        candidates_found=stats["total"],
        new_candidates=stats["new"],
        diff=diff,
    )
