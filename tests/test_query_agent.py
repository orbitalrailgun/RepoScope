from reposcope.ai.query_agent import generate_ai_query_terms
from reposcope.ai.schemas import QueryExpansion
from reposcope.profile import CompanyProfile


class _FakeLLMClient:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def complete_json(self, system_prompt, user_prompt, schema, **kwargs):
        self.calls.append((system_prompt, user_prompt))
        return self.result


def _profile(**overrides):
    base = dict(name="Acme Corp", aliases=["Acme"], brands=["AcmePay"], domains=["acme.com"])
    base.update(overrides)
    return CompanyProfile(**base)


def test_generates_code_and_repo_intents_per_term():
    llm = _FakeLLMClient(QueryExpansion(terms=["AcmeCloud"]))
    intents = generate_ai_query_terms(_profile(), llm, max_terms=10)

    code_intents = [i for i in intents if i.kind == "code" and i.term == "AcmeCloud"]
    repo_intents = [i for i in intents if i.kind == "repositories" and i.term == "AcmeCloud"]
    assert len(code_intents) > 1  # one per SECRET_KEYWORDS entry
    assert len(repo_intents) == 1


def test_filters_out_terms_already_known():
    llm = _FakeLLMClient(QueryExpansion(terms=["Acme Corp", "Acme", "AcmePay", "NewBrand"]))
    intents = generate_ai_query_terms(_profile(), llm)

    terms = {i.term for i in intents}
    assert "NewBrand" in terms
    assert "Acme Corp" not in terms
    assert "AcmePay" not in terms


def test_respects_max_terms_cap():
    llm = _FakeLLMClient(QueryExpansion(terms=[f"Term{i}" for i in range(20)]))
    intents = generate_ai_query_terms(_profile(), llm, max_terms=2)

    terms = {i.term for i in intents}
    assert len(terms) == 2


def test_llm_failure_returns_empty_list():
    llm = _FakeLLMClient(None)
    assert generate_ai_query_terms(_profile(), llm) == []


def test_prompt_never_includes_employee_data():
    llm = _FakeLLMClient(QueryExpansion(terms=[]))
    profile = _profile(
        employees=[{"name": "Ivan Petrov", "usernames": ["ipetrov"], "emails": ["i.petrov@acme.com"]}]
    )
    generate_ai_query_terms(profile, llm)

    _, user_prompt = llm.calls[0]
    assert "ipetrov" not in user_prompt
    assert "i.petrov@acme.com" not in user_prompt
    assert "Ivan Petrov" not in user_prompt
