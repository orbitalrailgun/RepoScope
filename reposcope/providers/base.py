from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal


@dataclass
class Candidate:
    provider: str
    kind: Literal["repo", "user"]
    external_id: str
    display_name: str
    url: str
    owner_login: str | None
    description: str | None
    matched_query: str
    evidence_snippet: str | None = None


class SourceProvider(ABC):
    """Common interface for platform adapters (GitHub, GitLab, Bitbucket, ...)."""

    name: str

    @abstractmethod
    def search_code(self, query: str) -> list[Candidate]: ...

    @abstractmethod
    def search_repositories(self, query: str) -> list[Candidate]: ...

    @abstractmethod
    def search_users(self, query: str) -> list[Candidate]: ...

    @abstractmethod
    def list_org_repos(self, org: str) -> list[Candidate]: ...

    @abstractmethod
    def list_user_repos(self, username: str) -> list[Candidate]: ...
