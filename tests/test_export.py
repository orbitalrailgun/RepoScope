import csv
import json

from reposcope.export.generic import export_candidates
from reposcope.providers.base import Candidate
from reposcope.storage.db import get_engine, init_db, session_scope
from reposcope.storage.repository import create_scan_run, finish_scan_run, upsert_candidate


def _seed_run(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    with session_scope(engine) as session:
        run = create_scan_run(session, "Acme Corp", "github")
        upsert_candidate(
            session,
            run,
            Candidate(
                provider="github",
                kind="repo",
                external_id="42",
                display_name="acme-corp/leaky-repo",
                url="https://github.com/acme-corp/leaky-repo",
                owner_login="acme-corp",
                description="oops",
                matched_query='"acme.com" password',
            ),
        )
        finish_scan_run(session, run, queries_run=1)
        return engine, run.id


def test_export_json(tmp_path):
    engine, run_id = _seed_run(tmp_path)
    out = tmp_path / "out.json"
    with session_scope(engine) as session:
        count = export_candidates(session, run_id, out, "json")

    assert count == 1
    data = json.loads(out.read_text())
    assert data[0]["url"] == "https://github.com/acme-corp/leaky-repo"
    assert data[0]["matched_query"] == '"acme.com" password'
    assert data[0]["confidence_score"] is None


def test_export_csv(tmp_path):
    engine, run_id = _seed_run(tmp_path)
    out = tmp_path / "out.csv"
    with session_scope(engine) as session:
        count = export_candidates(session, run_id, out, "csv")

    assert count == 1
    with out.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["owner_login"] == "acme-corp"
