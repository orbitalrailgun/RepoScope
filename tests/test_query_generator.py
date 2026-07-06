from pathlib import Path

from reposcope.profile import load_profile
from reposcope.profile.schema import CompanyProfile
from reposcope.query.generator import expand_email_patterns, generate_query_plan

EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.json"


def test_direct_lookups_from_orgs_and_employees():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github")

    org_lookups = [d.value for d in plan.direct if d.kind == "org_repos"]
    user_lookups = [d.value for d in plan.direct if d.kind == "user_repos"]

    assert org_lookups == ["acme-corp"]
    assert user_lookups == ["isidorov", "ivan.sidorov"]


def test_direct_lookups_are_scoped_per_provider():
    profile = load_profile(EXAMPLE_PROFILE)
    gitlab_plan = generate_query_plan(profile, "gitlab")
    bitbucket_plan = generate_query_plan(profile, "bitbucket")

    assert [d.value for d in gitlab_plan.direct if d.kind == "org_repos"] == []
    assert [d.value for d in bitbucket_plan.direct if d.kind == "org_repos"] == []


def test_known_email_intent_has_top_priority():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github", max_search_queries=50)

    assert plan.search[0].kind == "code"
    assert plan.search[0].term == "i.sidorov@acme.com"
    assert plan.search[0].keyword is None


def test_pattern_derived_emails_rank_below_known_ones():
    profile = load_profile(EXAMPLE_PROFILE)
    plan = generate_query_plan(profile, "github", max_search_queries=50)

    terms = [q.term for q in plan.search if q.kind == "code" and q.keyword is None]
    assert terms[0] == "i.sidorov@acme.com"  # known, priority 0
    assert "ivan.sidorov@acme.com" in terms  # {first}.{last}, priority 1
    assert "isidorov@acme.com" in terms  # {f}{last}, priority 1
    assert "ipsidorov@acme.com" in terms  # {f}{p}{surname}, priority 1
    assert terms.index("ivan.sidorov@acme.com") > terms.index("i.sidorov@acme.com")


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


def test_expand_email_patterns_skips_patronymic_placeholders_without_one():
    profile = CompanyProfile(
        name="Acme",
        email_patterns=["{first}.{last}@acme.com", "{f}{p}{surname}@acme.com"],
        employees=[{"first_name": "petr", "last_name": "ivanov"}],  # no patronymic
    )
    emails = expand_email_patterns(profile)
    assert emails == ["petr.ivanov@acme.com"]


def test_expand_email_patterns_skips_employees_without_first_or_last_name():
    profile = CompanyProfile(
        name="Acme",
        email_patterns=["{first}.{last}@acme.com"],
        employees=[{"name": "No structured name, just a display label"}],
    )
    assert expand_email_patterns(profile) == []
