from reposcope.ai.schemas import QueryExpansion, TriageBatch, TriageVerdict
from reposcope.pipeline.orchestrator import run_scan
from reposcope.profile import CompanyProfile
from reposcope.providers.base import Candidate
from reposcope.storage.db import get_engine, init_db, session_scope
from reposcope.storage.repository import list_candidates_for_run


class _FakeLLMClient:
    def __init__(self, query_result=None, triage_result=None):
        self.query_result = query_result
        self.triage_result = triage_result
        self.calls = []

    def complete_json(self, system_prompt, user_prompt, schema, **kwargs):
        self.calls.append((schema, user_prompt))
        return self.query_result if schema.__name__ == "QueryExpansion" else self.triage_result


class _FakeProvider:
    name = "github"

    def __init__(self):
        self.search_code_calls = []

    def render_query(self, intent):
        return f"{intent.term}:{intent.keyword}"

    def close(self):
        pass

    def list_org_repos(self, org):
        return []

    def list_user_repos(self, username):
        return []

    def search_code(self, query):
        self.search_code_calls.append(query)
        return []

    def search_repositories(self, query):
        return []

    def search_users(self, query):
        return []


def _profile() -> CompanyProfile:
    return CompanyProfile(name="Acme Corp", domains=["acme.com"])


def test_ai_queries_extend_search_plan_within_budget(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    provider = _FakeProvider()
    llm = _FakeLLMClient(query_result=QueryExpansion(terms=["AcmeX"]))

    with session_scope(engine) as session:
        run_scan(_profile(), session, provider, max_search_queries=20, llm_client=llm, ai_queries=True)

    assert any(q.startswith("AcmeX:") for q in provider.search_code_calls)


def test_ai_queries_do_not_exceed_max_search_queries(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    provider = _FakeProvider()
    llm = _FakeLLMClient(query_result=QueryExpansion(terms=["AcmeX"]))

    with session_scope(engine) as session:
        summary = run_scan(_profile(), session, provider, max_search_queries=3, llm_client=llm, ai_queries=True)

    assert summary.queries_run == 3
    assert not any(q.startswith("AcmeX:") for q in provider.search_code_calls)  # rule-based fills the whole budget first


def test_ai_disabled_by_default_even_with_llm_client(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    provider = _FakeProvider()
    llm = _FakeLLMClient(query_result=QueryExpansion(terms=["AcmeX"]))

    with session_scope(engine) as session:
        run_scan(_profile(), session, provider, max_search_queries=20, llm_client=llm)  # ai_queries/ai_triage default False

    assert llm.calls == []
    assert not any(q.startswith("AcmeX:") for q in provider.search_code_calls)


def test_ai_triage_populates_confidence_score(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    class _ProviderWithHit(_FakeProvider):
        def search_code(self, query):
            self.search_code_calls.append(query)
            return [
                Candidate(
                    provider="github",
                    kind="repo",
                    external_id="1",
                    display_name="randomuser/repo",
                    url="https://github.com/randomuser/repo",
                    owner_login="randomuser",
                    description=None,
                    matched_query=query,
                )
            ]

    provider = _ProviderWithHit()
    llm = _FakeLLMClient(
        triage_result=TriageBatch(
            verdicts=[TriageVerdict(candidate_id=1, confidence=0.3, category="false_positive", reason="unrelated")]
        )
    )

    with session_scope(engine) as session:
        summary = run_scan(_profile(), session, provider, max_search_queries=1, llm_client=llm, ai_triage=True)
        candidates = list_candidates_for_run(session, summary.scan_run_id)

        assert summary.ai_triaged == 1
        assert candidates[0].confidence_score == 0.3
        assert candidates[0].triage_category == "false_positive"
