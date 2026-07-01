from __future__ import annotations

import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from reposcope import __version__
from reposcope.config import get_settings
from reposcope.logging_config import configure_logging
from reposcope.profile import ProfileLoadError, load_profile

app = typer.Typer(add_completion=False, help="RepoScope - OSINT recon for company-linked public repositories.")
console = Console()

_EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "examples" / "company_profile.example.yaml"


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"reposcope {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(False, "--version", callback=_version_callback, is_eager=True, help="Show version and exit."),
) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)


@app.command("validate-profile")
def validate_profile(path: Path = typer.Argument(..., help="Path to a company profile YAML file.")) -> None:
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


@app.command("scan")
def scan(path: Path = typer.Argument(..., help="Path to a company profile YAML file.")) -> None:
    """Run a scan against configured providers (not yet implemented - see Phase 1)."""
    load_profile(path)  # validate early so scan fails fast on a bad profile
    console.print("[yellow]Scanning is not implemented yet (planned for Phase 1: GitHub provider MVP).[/yellow]")
    raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
