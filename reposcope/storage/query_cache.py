from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict

from sqlalchemy.orm import Session

from reposcope.providers.base import Candidate
from reposcope.storage.repository import get_cache_entry, upsert_cache_entry


def get_cached_candidates(session: Session, provider: str, cache_key: str, ttl_seconds: int) -> list[Candidate] | None:
    if ttl_seconds <= 0:
        return None

    row = get_cache_entry(session, provider, cache_key)
    if row is None:
        return None

    age = (dt.datetime.utcnow() - row.cached_at).total_seconds()
    if age > ttl_seconds:
        return None

    return [Candidate(**item) for item in json.loads(row.payload_json)]


def set_cached_candidates(session: Session, provider: str, cache_key: str, candidates: list[Candidate]) -> None:
    payload = json.dumps([asdict(c) for c in candidates])
    upsert_cache_entry(session, provider, cache_key, payload)
