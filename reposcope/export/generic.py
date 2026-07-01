from __future__ import annotations

import csv
import json
from pathlib import Path

from sqlalchemy.orm import Session

from reposcope.storage.repository import list_candidates_for_run

FIELDS = [
    "provider",
    "kind",
    "url",
    "owner_login",
    "display_name",
    "matched_query",
    "confidence_score",
    "triage_category",
    "triage_reason",
    "times_seen",
]


def _rows_for_runs(session: Session, scan_run_ids: list[int]) -> list[dict]:
    rows = []
    seen_candidate_ids: set[int] = set()

    for scan_run_id in scan_run_ids:
        for candidate in list_candidates_for_run(session, scan_run_id):
            if candidate.id in seen_candidate_ids:
                continue
            seen_candidate_ids.add(candidate.id)

            matched_queries = sorted(
                {e.matched_query for e in candidate.evidences if e.scan_run_id in scan_run_ids}
            )
            rows.append(
                {
                    "provider": candidate.provider,
                    "kind": candidate.kind,
                    "url": candidate.url,
                    "owner_login": candidate.owner_login,
                    "display_name": candidate.display_name,
                    "matched_query": "; ".join(matched_queries),
                    "confidence_score": candidate.confidence_score,  # null unless --ai-triage was used
                    "triage_category": candidate.triage_category,
                    "triage_reason": candidate.triage_reason,
                    "times_seen": candidate.times_seen,
                }
            )
    return rows


def export_candidates(session: Session, scan_run_ids: int | list[int], path: Path, fmt: str = "json") -> int:
    ids = [scan_run_ids] if isinstance(scan_run_ids, int) else list(scan_run_ids)
    rows = _rows_for_runs(session, ids)
    path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "json":
        path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    elif fmt == "csv":
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
    else:
        raise ValueError(f"unsupported export format: {fmt}")

    return len(rows)
