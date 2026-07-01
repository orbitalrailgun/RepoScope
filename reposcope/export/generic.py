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
    "times_seen",
]


def _rows_for_run(session: Session, scan_run_id: int) -> list[dict]:
    rows = []
    for candidate in list_candidates_for_run(session, scan_run_id):
        matched_queries = sorted({e.matched_query for e in candidate.evidences if e.scan_run_id == scan_run_id})
        rows.append(
            {
                "provider": candidate.provider,
                "kind": candidate.kind,
                "url": candidate.url,
                "owner_login": candidate.owner_login,
                "display_name": candidate.display_name,
                "matched_query": "; ".join(matched_queries),
                "confidence_score": None,  # populated once the AI triage agent lands (Phase 4)
                "times_seen": candidate.times_seen,
            }
        )
    return rows


def export_candidates(session: Session, scan_run_id: int, path: Path, fmt: str = "json") -> int:
    rows = _rows_for_run(session, scan_run_id)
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
