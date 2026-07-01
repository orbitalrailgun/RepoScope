from pathlib import Path

from reposcope.profile import load_profile
from reposcope.query.generator import generate_query_plan

EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.yaml"


def test_direct_lookups_from_orgs_and_employees():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github")

    org_lookups = [d.value for d in plan.direct if d.kind == "org_repos"]
    user_lookups = [d.value for d in plan.direct if d.kind == "user_repos"]

    assert org_lookups == ["acme-corp"]
    assert user_lookups == ["ipetrov", "ivan.petrov"]


def test_direct_lookups_are_scoped_per_provider():
    profile = load_profile(EXAMPLE_PROFILE)
    gitlab_plan = generate_query_plan(profile, "gitlab")
    bitbucket_plan = generate_query_plan(profile, "bitbucket")

    assert [d.value for d in gitlab_plan.direct if d.kind == "org_repos"] == []
    assert [d.value for d in bitbucket_plan.direct if d.kind == "org_repos"] == []


def test_email_intent_has_top_priority():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github", max_search_queries=50)

    assert plan.search[0].kind == "code"
    assert plan.search[0].term == "i.petrov@acme.com"
    assert plan.search[0].keyword is None


def test_search_intents_are_capped_and_deduped():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github", max_search_queries=5)

    assert len(plan.search) == 5
    keys = [(q.kind, q.term, q.keyword) for q in plan.search]
    assert len(keys) == len(set(keys))


def test_max_search_queries_zero_disables_search():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github", max_search_queries=0)
    assert plan.search == []


def test_empty_profile_signals_produce_no_search_intents():
    profile = load_profile(EXAMPLE_PROFILE)
    profile.domains = []
    profile.brands = []
    profile.aliases = []
    profile.employees = []
    profile.name = ""

    plan = generate_query_plan(profile, "github")
    assert plan.search == []
