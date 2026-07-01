from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from reposcope.config import Settings
from reposcope.profile import CompanyProfile
from reposcope.providers.github import GitHubProvider
from reposcope.query.generator import generate_github_queries
from reposcope.storage.repository import create_scan_run, finish_scan_run, upsert_candidate

logger = logging.getLogger(__name__)


@dataclass
class ScanSummary:
    scan_run_id: int
    queries_run: int
    candidates_found: int
    new_candidates: int


def run_github_scan(
    profile: CompanyProfile,
    settings: Settings,
    session: Session,
    *,
    max_search_queries: int = 20,
    provider: GitHubProvider | None = None,
) -> ScanSummary:
    plan = generate_github_queries(profile, max_search_queries=max_search_queries)
    run = create_scan_run(session, profile.name)

    owns_provider = provider is None
    provider = provider or GitHubProvider(tokens=settings.github_token_pool)
    queries_run = 0
    total = 0
    new = 0

    try:
        for lookup in plan.direct:
            candidates = (
                provider.list_org_repos(lookup.value)
                if lookup.kind == "org_repos"
                else provider.list_user_repos(lookup.value)
            )
            queries_run += 1
            new_here = 0
            for dto in candidates:
                _, is_new = upsert_candidate(session, run, dto)
                total += 1
                new += int(is_new)
                new_here += int(is_new)
            logger.info(
                "[direct] %s: %s -> %d repo(s) (%d new)", lookup.kind, lookup.value, len(candidates), new_here
            )

        for query in plan.search:
            if query.kind == "code":
                candidates = provider.search_code(query.query)
            elif query.kind == "repositories":
                candidates = provider.search_repositories(query.query)
            else:
                candidates = provider.search_users(query.query)
            queries_run += 1
            new_here = 0
            for dto in candidates:
                _, is_new = upsert_candidate(session, run, dto)
                total += 1
                new += int(is_new)
                new_here += int(is_new)
            logger.info(
                "[search:%s] %s -> %d result(s) (%d new)", query.kind, query.query, len(candidates), new_here
            )
    finally:
        if owns_provider:
            provider.close()

    finish_scan_run(session, run, queries_run=queries_run)
    return ScanSummary(
        scan_run_id=run.id,
        queries_run=queries_run,
        candidates_found=total,
        new_candidates=new,
    )
