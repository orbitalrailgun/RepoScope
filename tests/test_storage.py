from reposcope.providers.base import Candidate
from reposcope.storage.db import get_engine, init_db, session_scope
from reposcope.storage.repository import create_scan_run, finish_scan_run, list_candidates_for_run, upsert_candidate


def _dto(**overrides) -> Candidate:
    base = dict(
        provider="github",
        kind="repo",
        external_id="42",
        display_name="acme-corp/leaky-repo",
        url="https://github.com/acme-corp/leaky-repo",
        owner_login="acme-corp",
        description="oops",
        matched_query='"acme.com" password',
        evidence_snippet=None,
    )
    base.update(overrides)
    return Candidate(**base)


def test_upsert_dedupes_within_and_across_runs(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        run1 = create_scan_run(session, "Acme Corp", "github")
        _, is_new_1 = upsert_candidate(session, run1, _dto())
        _, is_new_2 = upsert_candidate(session, run1, _dto(matched_query='"acme.com" secret'))
        finish_scan_run(session, run1, queries_run=2)

        assert is_new_1 is True
        assert is_new_2 is False

        candidates = list_candidates_for_run(session, run1.id)
        assert len(candidates) == 1
        assert candidates[0].times_seen == 2

    with session_scope(engine) as session:
        run2 = create_scan_run(session, "Acme Corp", "github")
        _, is_new_3 = upsert_candidate(session, run2, _dto())
        finish_scan_run(session, run2, queries_run=1)

        assert is_new_3 is False
        candidate = list_candidates_for_run(session, run2.id)[0]
        assert candidate.times_seen == 3
