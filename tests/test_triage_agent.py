from reposcope.ai.schemas import TriageBatch, TriageVerdict
from reposcope.ai.triage_agent import triage_candidates
from reposcope.profile import CompanyProfile
from reposcope.storage.models import Candidate


class _FakeLLMClient:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def complete_json(self, system_prompt, user_prompt, schema):
        self.calls.append((system_prompt, user_prompt))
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


def test_known_owner_is_resolved_without_calling_llm():
    llm = _FakeLLMClient([])
    candidates = [_candidate(1, "acme-corp"), _candidate(2, "ipetrov")]

    verdicts = triage_candidates(_profile(), candidates, llm)

    assert verdicts[1][1] == "true_positive"
    assert verdicts[2][1] == "true_positive"
    assert llm.calls == []  # no LLM call needed, both matched deterministically


def test_unknown_owner_goes_to_llm():
    llm = _FakeLLMClient(
        [TriageBatch(verdicts=[TriageVerdict(candidate_id=3, confidence=0.2, category="false_positive", reason="unrelated")])]
    )
    candidates = [_candidate(3, "randomuser")]

    verdicts = triage_candidates(_profile(), candidates, llm)

    assert verdicts[3] == (0.2, "false_positive", "unrelated")
    assert len(llm.calls) == 1


def test_batches_are_split_by_batch_size():
    llm = _FakeLLMClient(
        [
            TriageBatch(verdicts=[TriageVerdict(candidate_id=i, confidence=0.5, category="needs_review", reason="r")])
            for i in range(1, 6)
        ]
    )
    candidates = [_candidate(i, f"user{i}") for i in range(1, 6)]

    verdicts = triage_candidates(_profile(), candidates, llm, batch_size=1)

    assert len(llm.calls) == 5
    assert len(verdicts) == 5


def test_failed_batch_leaves_candidates_unscored():
    llm = _FakeLLMClient([None])
    candidates = [_candidate(1, "randomuser")]

    verdicts = triage_candidates(_profile(), candidates, llm)
    assert verdicts == {}


def test_max_candidates_caps_llm_scored_set():
    llm = _FakeLLMClient(
        [TriageBatch(verdicts=[TriageVerdict(candidate_id=1, confidence=0.9, category="true_positive", reason="r")])]
    )
    candidates = [_candidate(1, "user1"), _candidate(2, "user2"), _candidate(3, "user3")]

    verdicts = triage_candidates(_profile(), candidates, llm, batch_size=10, max_candidates=1)

    assert len(llm.calls) == 1
    assert 2 not in verdicts
    assert 3 not in verdicts


def test_prompt_never_includes_employee_usernames_or_emails():
    llm = _FakeLLMClient([TriageBatch(verdicts=[])])
    candidates = [_candidate(9, "randomuser")]

    triage_candidates(_profile(), candidates, llm)

    _, user_prompt = llm.calls[0]
    assert "ipetrov" not in user_prompt
    assert "i.petrov@acme.com" not in user_prompt
