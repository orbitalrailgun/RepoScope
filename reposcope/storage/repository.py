from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from reposcope.providers.base import Candidate as CandidateDTO
from reposcope.storage.models import Candidate, Evidence, QueryCache, RateLimitState, ScanRun


def create_scan_run(session: Session, profile_name: str, provider: str) -> ScanRun:
    run = ScanRun(profile_name=profile_name, provider=provider)
    session.add(run)
    session.flush()
    return run


def finish_scan_run(session: Session, run: ScanRun, *, queries_run: int, status: str = "completed") -> None:
    run.finished_at = dt.datetime.utcnow()
    run.queries_run = queries_run
    run.status = status


def upsert_candidate(session: Session, run: ScanRun, dto: CandidateDTO) -> tuple[Candidate, bool]:
    stmt = select(Candidate).where(
        Candidate.provider == dto.provider,
        Candidate.kind == dto.kind,
        Candidate.external_id == dto.external_id,
    )
    existing = session.execute(stmt).scalar_one_or_none()
    is_new = existing is None

    if existing is None:
        existing = Candidate(
            provider=dto.provider,
            kind=dto.kind,
            external_id=dto.external_id,
            display_name=dto.display_name,
            url=dto.url,
            owner_login=dto.owner_login,
            description=dto.description,
        )
        session.add(existing)
    else:
        existing.last_seen_at = dt.datetime.utcnow()
        existing.times_seen += 1
        existing.display_name = dto.display_name
        existing.description = dto.description

    session.flush()
    session.add(
        Evidence(
            candidate_id=existing.id,
            scan_run_id=run.id,
            matched_query=dto.matched_query,
            snippet=dto.evidence_snippet,
        )
    )
    return existing, is_new


def update_triage(session: Session, candidate_id: int, *, confidence: float, category: str, reason: str) -> None:
    candidate = session.get(Candidate, candidate_id)
    if candidate is None:
        return
    candidate.confidence_score = confidence
    candidate.triage_category = category
    candidate.triage_reason = reason
    session.flush()


def list_candidates_for_run(session: Session, run_id: int) -> list[Candidate]:
    stmt = (
        select(Candidate)
        .join(Evidence, Evidence.candidate_id == Candidate.id)
        .where(Evidence.scan_run_id == run_id)
        .distinct()
    )
    return list(session.execute(stmt).scalars())


def get_previous_scan_run(session: Session, profile_name: str, provider: str, before_run_id: int) -> ScanRun | None:
    stmt = (
        select(ScanRun)
        .where(
            ScanRun.profile_name == profile_name,
            ScanRun.provider == provider,
            ScanRun.id < before_run_id,
        )
        .order_by(ScanRun.id.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()


def get_rate_limit_state(session: Session, provider: str, token_fingerprint: str) -> RateLimitState | None:
    stmt = select(RateLimitState).where(
        RateLimitState.provider == provider, RateLimitState.token_fingerprint == token_fingerprint
    )
    return session.execute(stmt).scalar_one_or_none()


def upsert_rate_limit_state(
    session: Session,
    provider: str,
    token_fingerprint: str,
    *,
    remaining: int | None,
    reset_at: float | None,
    cooldown_until: float,
) -> None:
    existing = get_rate_limit_state(session, provider, token_fingerprint)
    if existing is None:
        session.add(
            RateLimitState(
                provider=provider,
                token_fingerprint=token_fingerprint,
                remaining=remaining,
                reset_at=reset_at,
                cooldown_until=cooldown_until,
            )
        )
    else:
        existing.remaining = remaining
        existing.reset_at = reset_at
        existing.cooldown_until = cooldown_until
    session.flush()


def get_cache_entry(session: Session, provider: str, cache_key: str) -> QueryCache | None:
    stmt = select(QueryCache).where(QueryCache.provider == provider, QueryCache.cache_key == cache_key)
    return session.execute(stmt).scalar_one_or_none()


def upsert_cache_entry(session: Session, provider: str, cache_key: str, payload_json: str) -> None:
    existing = get_cache_entry(session, provider, cache_key)
    if existing is None:
        session.add(QueryCache(provider=provider, cache_key=cache_key, payload_json=payload_json))
    else:
        existing.payload_json = payload_json
        existing.cached_at = dt.datetime.utcnow()
    session.flush()
