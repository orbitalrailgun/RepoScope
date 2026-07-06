from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from reposcope.ai.llm_client import LLMClient
from reposcope.ai.query_agent import generate_ai_query_terms
from reposcope.ai.triage_agent import triage_candidates
from reposcope.pipeline.diff import ScanDiff, compute_scan_diff
from reposcope.profile import CompanyProfile
from reposcope.providers.base import Candidate, SourceProvider
from reposcope.query.generator import dedup_and_cap_intents, generate_query_plan
from reposcope.storage.query_cache import get_cached_candidates, set_cached_candidates
from reposcope.storage.repository import create_scan_run, finish_scan_run, list_candidates_for_run, update_triage, upsert_candidate

logger = logging.getLogger(__name__)


@dataclass
class ScanSummary:
    scan_run_id: int
    provider: str
    queries_run: int
    cache_hits: int
    candidates_found: int
    new_candidates: int
    ai_triaged: int
    diff: ScanDiff


def run_scan(
    profile: CompanyProfile,
    session: Session,
    provider: SourceProvider,
    *,
    max_search_queries: int = 20,
    cache_ttl_seconds: int = 21600,
    llm_client: LLMClient | None = None,
    ai_queries: bool = False,
    ai_triage: bool = False,
    ai_max_query_terms: int = 10,
    ai_triage_max_retries: int = 5,
    ai_triage_max_tokens: int | None = None,
    ai_max_triage_candidates: int = 100,
) -> ScanSummary:
    plan = generate_query_plan(profile, provider.name, max_search_queries=max_search_queries)

    if ai_queries and llm_client is not None:
        ai_intents = generate_ai_query_terms(profile, llm_client, max_terms=ai_max_query_terms)
        if ai_intents:
            plan.search = dedup_and_cap_intents(plan.search + ai_intents, max_search_queries)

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

    triaged = 0
    if ai_triage and llm_client is not None:
        candidates = list_candidates_for_run(session, run.id)
        verdicts = triage_candidates(
            profile,
            candidates,
            llm_client,
            max_retries=ai_triage_max_retries,
            max_tokens=ai_triage_max_tokens,
            max_candidates=ai_max_triage_candidates,
        )
        for candidate_id, (confidence, category, reason) in verdicts.items():
            update_triage(session, candidate_id, confidence=confidence, category=category, reason=reason)
        triaged = len(verdicts)

    diff = compute_scan_diff(session, run)
    return ScanSummary(
        scan_run_id=run.id,
        provider=provider.name,
        queries_run=stats["queries_run"],
        cache_hits=stats["cache_hits"],
        candidates_found=stats["total"],
        new_candidates=stats["new"],
        ai_triaged=triaged,
        diff=diff,
    )
