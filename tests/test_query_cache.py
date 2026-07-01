import datetime as dt

from reposcope.providers.base import Candidate
from reposcope.storage.db import get_engine, init_db, session_scope
from reposcope.storage.query_cache import get_cached_candidates, set_cached_candidates
from reposcope.storage.repository import get_cache_entry


def _candidate() -> Candidate:
    return Candidate(
        provider="github",
        kind="repo",
        external_id="1",
        display_name="acme/repo",
        url="https://github.com/acme/repo",
        owner_login="acme",
        description=None,
        matched_query="acme",
    )


def test_cache_roundtrip(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        assert get_cached_candidates(session, "github", "code:acme", ttl_seconds=3600) is None
        set_cached_candidates(session, "github", "code:acme", [_candidate()])

    with session_scope(engine) as session:
        cached = get_cached_candidates(session, "github", "code:acme", ttl_seconds=3600)
        assert cached is not None
        assert cached[0].url == "https://github.com/acme/repo"


def test_expired_cache_entry_is_ignored(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        set_cached_candidates(session, "github", "code:acme", [_candidate()])
        row = get_cache_entry(session, "github", "code:acme")
        row.cached_at = dt.datetime.utcnow() - dt.timedelta(hours=1)

    with session_scope(engine) as session:
        assert get_cached_candidates(session, "github", "code:acme", ttl_seconds=60) is None


def test_zero_ttl_disables_cache(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        set_cached_candidates(session, "github", "code:acme", [_candidate()])

    with session_scope(engine) as session:
        assert get_cached_candidates(session, "github", "code:acme", ttl_seconds=0) is None
