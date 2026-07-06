from reposcope.ai.schemas import TriageBatch, TriageVerdict
from reposcope.ai.triage_agent import triage_candidates
from reposcope.profile import CompanyProfile
from reposcope.storage.models import Candidate


class _FakeLLMClient:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []
        self.kwargs_seen = []

    def complete_json(self, system_prompt, user_prompt, schema, **kwargs):
        self.calls.append((system_prompt, user_prompt))
        self.kwargs_seen.append(kwargs)
        return self.results.pop(0) if self.results else None


def _profile(**overrides):
    base = dict(
        name="Acme Corp",
        domains=["acme.com"],
        known_orgs={"github": ["acme-corp"]},
        employees=[{"name": "Ivan Petrov", "usernames": ["ipetrov"], "emails": ["i.petrov@acme.com"]}],
    )
    base.update(overrides)
    return CompanyProfile(**base)


def _candidate(id_, owner_login, **overrides) -> Candidate:
    base = dict(
        id=id_,
        provider="github",
        kind="repo",
        external_id=str(id_),
        display_name=f"{owner_login}/repo",
        url=f"https://github.com/{owner_login}/repo",
        owner_login=owner_login,
        description=None,
    )
    base.update(overrides)
    return Candidate(**base)


def _triage(*args, **kwargs):
    kwargs.setdefault("show_progress", False)
    return triage_candidates(*args, **kwargs)


def test_known_owner_is_resolved_without_calling_llm():
    llm = _FakeLLMClient([])
    candidates = [_candidate(1, "acme-corp"), _candidate(2, "ipetrov")]

    verdicts = _triage(_profile(), candidates, llm)

    assert verdicts[1][1] == "true_positive"
    assert verdicts[2][1] == "true_positive"
    assert llm.calls == []  # no LLM call needed, both matched deterministically


def test_unknown_owner_goes_to_llm():
    llm = _FakeLLMClient(
        [TriageBatch(verdicts=[TriageVerdict(candidate_id=3, confidence=0.2, category="false_positive", reason="unrelated")])]
    )
    candidates = [_candidate(3, "randomuser")]

    verdicts = _triage(_profile(), candidates, llm)

    assert verdicts[3] == (0.2, "false_positive", "unrelated")
    assert len(llm.calls) == 1


def test_each_candidate_gets_its_own_call():
    llm = _FakeLLMClient(
        [
            TriageBatch(verdicts=[TriageVerdict(candidate_id=i, confidence=0.5, category="needs_review", reason="r")])
            for i in range(1, 6)
        ]
    )
    candidates = [_candidate(i, f"user{i}") for i in range(1, 6)]

    verdicts = _triage(_profile(), candidates, llm)

    assert len(llm.calls) == 5
    assert len(verdicts) == 5


def test_max_candidates_caps_llm_scored_set():
    llm = _FakeLLMClient(
        [TriageBatch(verdicts=[TriageVerdict(candidate_id=1, confidence=0.9, category="true_positive", reason="r")])]
    )
    candidates = [_candidate(1, "user1"), _candidate(2, "user2"), _candidate(3, "user3")]

    verdicts = _triage(_profile(), candidates, llm, max_candidates=1)

    assert len(llm.calls) == 1
    assert 2 not in verdicts
    assert 3 not in verdicts


def test_candidate_is_recovered_after_a_failed_attempt():
    llm = _FakeLLMClient(
        [
            None,  # first attempt: transient failure
            TriageBatch(verdicts=[TriageVerdict(candidate_id=1, confidence=0.7, category="needs_review", reason="r")]),
        ]
    )
    candidates = [_candidate(1, "randomuser")]

    verdicts = _triage(_profile(), candidates, llm)

    assert verdicts[1] == (0.7, "needs_review", "r")
    assert len(llm.calls) == 2


def test_mismatched_candidate_id_counts_as_a_failed_attempt():
    llm = _FakeLLMClient(
        [
            TriageBatch(verdicts=[TriageVerdict(candidate_id=999, confidence=0.7, category="needs_review", reason="wrong id")]),
            TriageBatch(verdicts=[TriageVerdict(candidate_id=1, confidence=0.3, category="false_positive", reason="right id")]),
        ]
    )
    candidates = [_candidate(1, "randomuser")]

    verdicts = _triage(_profile(), candidates, llm)

    assert verdicts[1] == (0.3, "false_positive", "right id")
    assert len(llm.calls) == 2


def test_persistent_failure_gives_up_after_max_retries(caplog):
    llm = _FakeLLMClient([None, None])
    candidates = [_candidate(1, "randomuser")]

    with caplog.at_level("WARNING"):
        verdicts = _triage(_profile(), candidates, llm, max_retries=2)

    assert verdicts == {}
    assert len(llm.calls) == 2
    assert any("Giving up on candidate_id=1 after 2 attempts" in r.message for r in caplog.records)


def test_default_max_retries_is_five():
    llm = _FakeLLMClient([None, None, None, None, None])
    candidates = [_candidate(1, "randomuser")]

    verdicts = _triage(_profile(), candidates, llm)

    assert verdicts == {}
    assert len(llm.calls) == 5


def test_max_tokens_has_a_generous_default():
    llm = _FakeLLMClient(
        [TriageBatch(verdicts=[TriageVerdict(candidate_id=1, confidence=0.5, category="needs_review", reason="r")])]
    )
    _triage(_profile(), [_candidate(1, "user1")], llm)
    assert llm.kwargs_seen[0]["max_tokens"] == 128000


def test_max_tokens_is_forwarded_when_configured():
    llm = _FakeLLMClient(
        [TriageBatch(verdicts=[TriageVerdict(candidate_id=1, confidence=0.5, category="needs_review", reason="r")])]
    )
    _triage(_profile(), [_candidate(1, "user1")], llm, max_tokens=500)
    assert llm.kwargs_seen[0]["max_tokens"] == 500


def test_prompt_never_includes_employee_usernames_or_emails():
    llm = _FakeLLMClient([TriageBatch(verdicts=[])])
    candidates = [_candidate(9, "randomuser")]

    _triage(_profile(), candidates, llm)

    _, user_prompt = llm.calls[0]
    assert "ipetrov" not in user_prompt
    assert "i.petrov@acme.com" not in user_prompt
