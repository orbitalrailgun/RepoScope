import json
from pathlib import Path

from typer.testing import CliRunner

import reposcope.cli as cli_module
from reposcope.cli import app
from reposcope.providers.base import Candidate

runner = CliRunner()
EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.yaml"


class FakeGitHubProvider:
    name = "github"

    def __init__(self, tokens=None, **kwargs):
        self.tokens = tokens

    def close(self):
        pass

    def render_query(self, intent):
        return f'"{intent.term}" {intent.keyword}' if intent.keyword else f'"{intent.term}"'

    def list_org_repos(self, org):
        return [
            Candidate(
                provider="github",
                kind="repo",
                external_id="1",
                display_name=f"{org}/repo1",
                url=f"https://github.com/{org}/repo1",
                owner_login=org,
                description=None,
                matched_query=f"org:{org}",
            )
        ]

    def list_user_repos(self, username):
        return []

    def search_code(self, query):
        return [
            Candidate(
                provider="github",
                kind="repo",
                external_id="2",
                display_name="acme-corp/leak",
                url="https://github.com/acme-corp/leak",
                owner_login="acme-corp",
                description=None,
                matched_query=query,
                evidence_snippet="password = 'hunter2'",
            )
        ]

    def search_repositories(self, query):
        return []

    def search_users(self, query):
        return []


def test_scan_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("REPOSCOPE_DB_DSN", f"sqlite:///{tmp_path}/reposcope.db")
    monkeypatch.delenv("GITHUB_TOKENS", raising=False)
    monkeypatch.setattr(cli_module, "build_provider", lambda name, settings, session: FakeGitHubProvider())

    export_path = tmp_path / "results.json"
    result = runner.invoke(
        app,
        [
            "scan",
            str(EXAMPLE_PROFILE),
            "--provider",
            "github",
            "--export",
            str(export_path),
            "--max-search-queries",
            "3",
        ],
    )

    assert result.exit_code == 0, result.stdout
    assert "Candidates found" in result.stdout
    assert export_path.exists()

    rows = json.loads(export_path.read_text())
    urls = {row["url"] for row in rows}
    assert "https://github.com/acme-corp/repo1" in urls
    assert "https://github.com/acme-corp/leak" in urls
