from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from reposcope.providers.base import Candidate as CandidateDTO
from reposcope.storage.models import Candidate, Evidence, ScanRun


def create_scan_run(session: Session, profile_name: str) -> ScanRun:
    run = ScanRun(profile_name=profile_name)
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


def list_candidates_for_run(session: Session, run_id: int) -> list[Candidate]:
    stmt = (
        select(Candidate)
        .join(Evidence, Evidence.candidate_id == Candidate.id)
        .where(Evidence.scan_run_id == run_id)
        .distinct()
    )
    return list(session.execute(stmt).scalars())
