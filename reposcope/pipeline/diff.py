from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from reposcope.storage.models import Candidate, ScanRun
from reposcope.storage.repository import get_previous_scan_run, list_candidates_for_run


@dataclass
class ScanDiff:
    previous_run_id: int | None
    new_candidates: list[Candidate]
    missing_candidates: list[Candidate]


def compute_scan_diff(session: Session, run: ScanRun) -> ScanDiff:
    """Compare this run's candidates against the previous run for the same profile+provider.

    "missing" candidates were matched last time but not this time - that can mean the
    repo/user is genuinely gone (deleted, renamed, made private), or simply that the
    capped query set for this run didn't happen to re-surface it. Treat it as a signal
    to double-check, not a hard guarantee the repo disappeared.
    """
    previous = get_previous_scan_run(session, run.profile_name, run.provider, run.id)
    current_candidates = {c.id: c for c in list_candidates_for_run(session, run.id)}

    if previous is None:
        return ScanDiff(previous_run_id=None, new_candidates=list(current_candidates.values()), missing_candidates=[])

    previous_candidates = {c.id: c for c in list_candidates_for_run(session, previous.id)}
    new_ids = current_candidates.keys() - previous_candidates.keys()
    missing_ids = previous_candidates.keys() - current_candidates.keys()

    return ScanDiff(
        previous_run_id=previous.id,
        new_candidates=[current_candidates[i] for i in new_ids],
        missing_candidates=[previous_candidates[i] for i in missing_ids],
    )
