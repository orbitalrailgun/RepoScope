import json
from pathlib import Path

from typer.testing import CliRunner

from reposcope.cli import app

runner = CliRunner()
EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.json"


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "reposcope" in result.stdout


def test_validate_profile_ok():
    result = runner.invoke(app, ["validate-profile", str(EXAMPLE_PROFILE)])
    assert result.exit_code == 0
    assert "Profile is valid" in result.stdout


def test_validate_profile_missing_file():
    result = runner.invoke(app, ["validate-profile", "nope.json"])
    assert result.exit_code == 1


def test_validate_profile_invalid_json(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json")
    result = runner.invoke(app, ["validate-profile", str(bad)])
    assert result.exit_code == 1
    assert "Invalid profile" in result.stdout


def test_init_profile_refuses_overwrite(tmp_path):
    target = tmp_path / "profile.json"
    target.write_text(json.dumps({"company": {"name": "X"}}))
    result = runner.invoke(app, ["init-profile", str(target)])
    assert result.exit_code == 1
    assert "Refusing" in result.stdout


def test_init_profile_creates_file(tmp_path):
    target = tmp_path / "new_profile.json"
    result = runner.invoke(app, ["init-profile", str(target)])
    assert result.exit_code == 0
    assert target.exists()
    json.loads(target.read_text())  # must be valid JSON
