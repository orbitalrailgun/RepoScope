from pathlib import Path

import pytest

from reposcope.profile import ProfileLoadError, load_profile
from reposcope.profile.schema import CompanyProfile

EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.yaml"


def test_load_example_profile():
    profile = load_profile(EXAMPLE_PROFILE)
    assert profile.name == "Acme Corp"
    assert "acme.com" in profile.domains
    assert profile.known_orgs.github == ["acme-corp"]
    assert len(profile.employees) == 1
    assert profile.employees[0].usernames == ["ipetrov", "ivan.petrov"]


def test_missing_file_raises():
    with pytest.raises(ProfileLoadError):
        load_profile("does/not/exist.yaml")


def test_profile_requires_identifying_signal():
    with pytest.raises(ValueError):
        CompanyProfile()


def test_profile_accepts_minimal_domain_only():
    profile = CompanyProfile(name="", domains=["acme.com"])
    assert profile.domains == ["acme.com"]
