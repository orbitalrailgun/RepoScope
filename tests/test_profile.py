from pathlib import Path

import pytest

from reposcope.profile import ProfileLoadError, load_profile
from reposcope.profile.schema import CompanyProfile

EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.json"


def test_load_example_profile():
    profile = load_profile(EXAMPLE_PROFILE)
    assert profile.name == "Acme Corp"
    assert "acme.com" in profile.domains
    assert profile.known_orgs.github == ["acme-corp"]
    assert len(profile.employees) == 1

    employee = profile.employees[0]
    assert employee.usernames == ["isidorov", "ivan.sidorov"]
    assert employee.first_name == "ivan"
    assert employee.patronymic == "petrovich"
    assert employee.last_name == "sidorov"


def test_missing_file_raises():
    with pytest.raises(ProfileLoadError):
        load_profile("does/not/exist.json")


def test_invalid_json_raises_with_clear_message(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ProfileLoadError, match="invalid JSON"):
        load_profile(bad)


def test_profile_requires_identifying_signal():
    with pytest.raises(ValueError):
        CompanyProfile()


def test_profile_accepts_minimal_domain_only():
    profile = CompanyProfile(name="", domains=["acme.com"])
    assert profile.domains == ["acme.com"]


def test_employee_fields_are_all_optional():
    employee = CompanyProfile(name="Acme", employees=[{}]).employees[0]
    assert employee.name == ""
    assert employee.first_name is None
    assert employee.patronymic is None
    assert employee.last_name is None
    assert employee.usernames == []
    assert employee.emails == []
