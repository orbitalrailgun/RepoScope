from __future__ import annotations

import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from reposcope import __version__
from reposcope.ai.llm_client import LLMClient
from reposcope.config import get_settings
from reposcope.export.generic import export_candidates
from reposcope.logging_config import configure_logging
from reposcope.pipeline.orchestrator import run_scan
from reposcope.profile import ProfileLoadError, load_profile
from reposcope.providers.factory import PROVIDER_NAMES, build_provider
from reposcope.storage.db import get_engine, init_db, session_scope

app = typer.Typer(add_completion=False, help="RepoScope - OSINT recon for company-linked public repositories.")
console = Console()

_EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.json"


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"reposcope {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(False, "--version", callback=_version_callback, is_eager=True, help="Show version and exit."),
    log_file: Path = typer.Option(None, "--log-file", help="Also write full logs to this file (in addition to the console)."),
) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, log_file=log_file)


@app.command("validate-profile")
def validate_profile(path: Path = typer.Argument(..., help="Path to a company profile JSON file.")) -> None:
    """Load a company profile and print a summary, or report validation errors."""
    try:
        profile = load_profile(path)
    except ProfileLoadError as exc:
        console.print(f"[red]Invalid profile:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    except Exception as exc:  # pydantic ValidationError etc.
        console.print(f"[red]Invalid profile:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    table = Table(title=f"Company profile: {profile.name}")
    table.add_column("Field")
    table.add_column("Value")
    table.add_row("Aliases", ", ".join(profile.aliases) or "-")
    table.add_row("Brands", ", ".join(profile.brands) or "-")
    table.add_row("Domains", ", ".join(profile.domains) or "-")
    table.add_row("Known GitHub orgs", ", ".join(profile.known_orgs.github) or "-")
    table.add_row("Known GitLab orgs", ", ".join(profile.known_orgs.gitlab) or "-")
    table.add_row("Known Bitbucket orgs", ", ".join(profile.known_orgs.bitbucket) or "-")
    table.add_row("Employees", str(len(profile.employees)))
    console.print(table)
    console.print("[green]Profile is valid.[/green]")


@app.command("init-profile")
def init_profile(path: Path = typer.Argument(..., help="Where to create a new company profile from the template.")) -> None:
    """Copy the example company profile template to a new file."""
    if path.exists():
        console.print(f"[red]Refusing to overwrite existing file:[/red] {path}")
        raise typer.Exit(code=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_EXAMPLE_PROFILE, path)
    console.print(f"[green]Created profile template at {path}[/green] - edit it, then run `reposcope validate-profile {path}`.")


def _missing_credentials_hint(provider_name: str, settings) -> str | None:
    if provider_name == "github" and not settings.github_token_pool:
        return "No GITHUB_TOKENS configured - running anonymous (code search will be skipped)."
    if provider_name == "gitlab" and not settings.gitlab_token_pool:
        return "No GITLAB_TOKENS configured - running anonymous (lower rate limits, blob search may be restricted)."
    if provider_name == "bitbucket" and not (settings.bitbucket_username and settings.bitbucket_app_password_pool):
        return "No BITBUCKET_USERNAME/BITBUCKET_APP_PASSWORDS configured - running anonymous (public workspaces only, no search API exists anyway)."
    return None


@app.command("scan")
def scan(
    path: Path = typer.Argument(..., help="Path to a company profile JSON file."),
    providers: list[str] = typer.Option(
        list(PROVIDER_NAMES), "--provider", help="Provider(s) to scan (repeatable). Defaults to all of: " + ", ".join(PROVIDER_NAMES)
    ),
    export_path: Path = typer.Option(None, "--export", "-o", help="Write combined results across all scanned providers to this file."),
    export_format: str = typer.Option("json", "--format", help="Export format: json or csv."),
    max_search_queries: int = typer.Option(
        20, "--max-search-queries", help="Cap on search-API queries per provider (code/repositories/users share one rate-limit bucket)."
    ),
    cache_ttl_seconds: int = typer.Option(
        None, "--cache-ttl-seconds", help="Reuse cached query results younger than this (default: REPOSCOPE_CACHE_TTL_SECONDS, 0 disables caching)."
    ),
    ai_queries: bool = typer.Option(
        False, "--ai-queries/--no-ai-queries", help="Ask the configured LLM for extra company/brand-name search terms (never sees employee data)."
    ),
    ai_triage: bool = typer.Option(
        False, "--ai-triage/--no-ai-triage", help="Ask the configured LLM to score candidate relevance (fills confidence_score in export)."
    ),
) -> None:
    """Search configured providers (GitHub/GitLab/Bitbucket) for repositories/users linked to the company profile."""
    profile = load_profile(path)
    settings = get_settings()
    ttl = settings.cache_ttl_seconds if cache_ttl_seconds is None else cache_ttl_seconds

    unknown = sorted(set(providers) - set(PROVIDER_NAMES))
    if unknown:
        console.print(f"[red]Unknown provider(s): {', '.join(unknown)}. Expected one of: {', '.join(PROVIDER_NAMES)}.[/red]")
        raise typer.Exit(code=1)

    llm_client = None
    if ai_queries or ai_triage:
        llm_client = LLMClient(settings.llm_base_url, settings.llm_api_key, settings.llm_model)
        console.print(f"[cyan]AI enabled via {settings.llm_base_url} (model={settings.llm_model}).[/cyan]")

    engine = get_engine(settings.db_dsn)
    init_db(engine)

    scan_run_ids: list[int] = []

    with session_scope(engine) as session:
        for provider_name in providers:
            hint = _missing_credentials_hint(provider_name, settings)
            if hint:
                console.print(f"[yellow]{hint}[/yellow]")

            provider = build_provider(provider_name, settings, session)
            try:
                summary = run_scan(
                    profile,
                    session,
                    provider,
                    max_search_queries=max_search_queries,
                    cache_ttl_seconds=ttl,
                    llm_client=llm_client,
                    ai_queries=ai_queries,
                    ai_triage=ai_triage,
                    ai_max_query_terms=settings.ai_max_query_terms,
                    ai_triage_max_retries=settings.ai_triage_max_retries,
                    ai_triage_max_tokens=settings.ai_triage_max_tokens,
                    ai_max_triage_candidates=settings.ai_max_triage_candidates,
                )
            finally:
                provider.close()

            scan_run_ids.append(summary.scan_run_id)

            table = Table(title=f"[{provider_name}] Scan #{summary.scan_run_id} - {profile.name}")
            table.add_column("Metric")
            table.add_column("Value")
            table.add_row("Queries run", str(summary.queries_run))
            table.add_row("Cache hits", str(summary.cache_hits))
            table.add_row("Candidates found", str(summary.candidates_found))
            table.add_row("New candidates (ever seen)", str(summary.new_candidates))
            if ai_triage:
                table.add_row("AI-triaged candidates", str(summary.ai_triaged))
            if summary.diff.previous_run_id is None:
                table.add_row("Compared to previous scan", "no previous scan of this profile+provider")
            else:
                prev_id = summary.diff.previous_run_id
                table.add_row(f"New since scan #{prev_id}", str(len(summary.diff.new_candidates)))
                table.add_row(f"No longer found since scan #{prev_id}", str(len(summary.diff.missing_candidates)))
            console.print(table)

            if summary.diff.missing_candidates:
                console.print("[yellow]No longer found (may be deleted/renamed/private, or just outside this run's query cap):[/yellow]")
                for candidate in summary.diff.missing_candidates:
                    console.print(f"  - {candidate.url}")

        if export_path:
            count = export_candidates(session, scan_run_ids, export_path, export_format)
            console.print(f"[green]Exported {count} candidates to {export_path}[/green]")


if __name__ == "__main__":
    app()
