from pathlib import Path

from reposcope.profile import load_profile
from reposcope.query.generator import generate_github_queries

EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.yaml"


def test_direct_lookups_from_orgs_and_employees():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_github_queries(profile)

    org_lookups = [d.value for d in plan.direct if d.kind == "org_repos"]
    user_lookups = [d.value for d in plan.direct if d.kind == "user_repos"]

    assert org_lookups == ["acme-corp"]
    assert user_lookups == ["ipetrov", "ivan.petrov"]


def test_email_query_has_top_priority():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_github_queries(profile, max_search_queries=50)

    assert plan.search[0].kind == "code"
    assert plan.search[0].query == '"i.petrov@acme.com"'


def test_search_queries_are_capped_and_deduped():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_github_queries(profile, max_search_queries=5)

    assert len(plan.search) == 5
    keys = [(q.kind, q.query) for q in plan.search]
    assert len(keys) == len(set(keys))


def test_empty_profile_signals_produce_no_search_queries():
    profile = load_profile(EXAMPLE_PROFILE)
    profile.domains = []
    profile.brands = []
    profile.aliases = []
    profile.employees = []
    profile.name = ""

    plan = generate_github_queries(profile)
    assert plan.search == []
