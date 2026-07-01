from __future__ import annotations

from sqlalchemy.orm import Session

from reposcope.config import Settings
from reposcope.providers.base import SourceProvider
from reposcope.providers.bitbucket import BitbucketProvider
from reposcope.providers.github import GitHubProvider
from reposcope.providers.gitlab import GitLabProvider
from reposcope.ratelimit.sql_state_store import SqlTokenStateStore

PROVIDER_NAMES = ("github", "gitlab", "bitbucket")


def build_provider(name: str, settings: Settings, session: Session) -> SourceProvider:
    state_store = SqlTokenStateStore(session)

    if name == "github":
        return GitHubProvider(tokens=settings.github_token_pool, state_store=state_store)
    if name == "gitlab":
        return GitLabProvider(
            tokens=settings.gitlab_token_pool, base_url=settings.gitlab_base_url, state_store=state_store
        )
    if name == "bitbucket":
        return BitbucketProvider(
            username=settings.bitbucket_username,
            app_passwords=settings.bitbucket_app_password_pool,
            state_store=state_store,
        )
    raise ValueError(f"unknown provider: {name!r} (expected one of {PROVIDER_NAMES})")
