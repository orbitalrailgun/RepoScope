from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from reposcope.pipeline.diff import ScanDiff, compute_scan_diff
from reposcope.profile import CompanyProfile
from reposcope.providers.base import Candidate, SourceProvider
from reposcope.query.generator import generate_query_plan
from reposcope.storage.query_cache import get_cached_candidates, set_cached_candidates
from reposcope.storage.repository import create_scan_run, finish_scan_run, upsert_candidate

logger = logging.getLogger(__name__)


@dataclass
class ScanSummary:
    scan_run_id: int
    provider: str
    queries_run: int
    cache_hits: int
    candidates_found: int
    new_candidates: int
    diff: ScanDiff


def run_scan(
    profile: CompanyProfile,
    session: Session,
    provider: SourceProvider,
    *,
    max_search_queries: int = 20,
    cache_ttl_seconds: int = 21600,
) -> ScanSummary:
    plan = generate_query_plan(profile, provider.name, max_search_queries=max_search_queries)
    run = create_scan_run(session, profile.name, provider.name)

    stats = {"queries_run": 0, "cache_hits": 0, "total": 0, "new": 0}

    def _execute(cache_key: str, label: str, fetch) -> list[Candidate]:
        cached = get_cached_candidates(session, provider.name, cache_key, cache_ttl_seconds)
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

    for lookup in plan.direct:
        fetch = (
            (lambda org=lookup.value: provider.list_org_repos(org))
            if lookup.kind == "org_repos"
            else (lambda user=lookup.value: provider.list_user_repos(user))
        )
        _execute(f"{lookup.kind}:{lookup.value}", f"[{provider.name}][direct] {lookup.kind}: {lookup.value}", fetch)

    for intent in plan.search:
        query_str = provider.render_query(intent)
        if intent.kind == "code":
            fetch = lambda q=query_str: provider.search_code(q)  # noqa: E731
        elif intent.kind == "repositories":
            fetch = lambda q=query_str: provider.search_repositories(q)  # noqa: E731
        else:
            fetch = lambda q=query_str: provider.search_users(q)  # noqa: E731
        _execute(f"{intent.kind}:{query_str}", f"[{provider.name}][search:{intent.kind}] {query_str}", fetch)

    finish_scan_run(session, run, queries_run=stats["queries_run"])
    diff = compute_scan_diff(session, run)
    return ScanSummary(
        scan_run_id=run.id,
        provider=provider.name,
        queries_run=stats["queries_run"],
        cache_hits=stats["cache_hits"],
        candidates_found=stats["total"],
        new_candidates=stats["new"],
        diff=diff,
    )
