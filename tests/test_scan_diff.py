from reposcope.pipeline.diff import compute_scan_diff
from reposcope.providers.base import Candidate
from reposcope.storage.db import get_engine, init_db, session_scope
from reposcope.storage.repository import create_scan_run, finish_scan_run, upsert_candidate


def _candidate(external_id: str) -> Candidate:
    return Candidate(
        provider="github",
        kind="repo",
        external_id=external_id,
        display_name=f"acme/repo-{external_id}",
        url=f"https://github.com/acme/repo-{external_id}",
        owner_login="acme",
        description=None,
        matched_query="acme",
    )


def test_first_scan_has_no_previous_run(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        run = create_scan_run(session, "Acme Corp", "github")
        upsert_candidate(session, run, _candidate("A"))
        finish_scan_run(session, run, queries_run=1)

        diff = compute_scan_diff(session, run)
        assert diff.previous_run_id is None
        assert {c.external_id for c in diff.new_candidates} == {"A"}
        assert diff.missing_candidates == []


def test_diff_detects_new_and_missing_candidates(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        run1 = create_scan_run(session, "Acme Corp", "github")
        upsert_candidate(session, run1, _candidate("A"))
        upsert_candidate(session, run1, _candidate("B"))
        finish_scan_run(session, run1, queries_run=1)
        run1_id = run1.id

    with session_scope(engine) as session:
        run2 = create_scan_run(session, "Acme Corp", "github")
        upsert_candidate(session, run2, _candidate("B"))
        upsert_candidate(session, run2, _candidate("C"))
        finish_scan_run(session, run2, queries_run=1)

        diff = compute_scan_diff(session, run2)
        assert diff.previous_run_id == run1_id
        assert {c.external_id for c in diff.new_candidates} == {"C"}
        assert {c.external_id for c in diff.missing_candidates} == {"A"}


def test_diff_is_scoped_to_the_same_profile(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        run1 = create_scan_run(session, "Other Corp", "github")
        upsert_candidate(session, run1, _candidate("A"))
        finish_scan_run(session, run1, queries_run=1)

    with session_scope(engine) as session:
        run2 = create_scan_run(session, "Acme Corp", "github")
        upsert_candidate(session, run2, _candidate("B"))
        finish_scan_run(session, run2, queries_run=1)

        diff = compute_scan_diff(session, run2)
        assert diff.previous_run_id is None  # no prior "Acme Corp" run, "Other Corp" doesn't count


def test_diff_is_scoped_to_the_same_provider(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        run1 = create_scan_run(session, "Acme Corp", "github")
        upsert_candidate(session, run1, _candidate("A"))
        finish_scan_run(session, run1, queries_run=1)

    with session_scope(engine) as session:
        run2 = create_scan_run(session, "Acme Corp", "gitlab")
        upsert_candidate(session, run2, _candidate("B"))
        finish_scan_run(session, run2, queries_run=1)

        diff = compute_scan_diff(session, run2)
        assert diff.previous_run_id is None  # no prior GitLab run of this profile, GitHub run doesn't count
