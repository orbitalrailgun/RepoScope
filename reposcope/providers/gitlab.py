from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote

import httpx

from reposcope.providers.base import Candidate, SourceProvider
from reposcope.query.generator import SearchIntent
from reposcope.ratelimit.token_pool import TokenPool, TokenStateStore

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://gitlab.com"
PER_PAGE = 100
MAX_PAGES = 3
MAX_RETRIES = 4
UNKNOWN_LIMIT_BACKOFF = 60.0

_SEARCH_SCOPE = {"code": "blobs", "repositories": "projects", "users": "users"}


class GitLabProvider(SourceProvider):
    """Global code search (scope=blobs) requires authentication on gitlab.com (confirmed:
    anonymous requests get 401) and may additionally require the target instance to have
    Advanced Search (Elasticsearch) enabled for self-hosted instances. Without a working
    token this provider just logs the failure and returns no results for that query,
    same graceful-degradation pattern as GitHub's anonymous code search skip."""

    name = "gitlab"

    def __init__(
        self,
        tokens: list[str] | None = None,
        base_url: str = DEFAULT_BASE_URL,
        client: httpx.Client | None = None,
        state_store: TokenStateStore | None = None,
    ) -> None:
        self.pool = TokenPool(tokens or [], provider=self.name, state_store=state_store)
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=30.0)
        self._project_cache: dict[int, dict[str, Any]] = {}

    def close(self) -> None:
        self.client.close()

    # -- public API ----------------------------------------------------

    def render_query(self, intent: SearchIntent) -> str:
        if intent.kind == "code" and intent.keyword:
            return f"{intent.term} {intent.keyword}"
        return intent.term

    def search_code(self, query: str) -> list[Candidate]:
        items = self._search("blobs", query)
        return [self._blob_to_candidate(item, query) for item in items]

    def search_repositories(self, query: str) -> list[Candidate]:
        items = self._search("projects", query)
        return [self._project_to_candidate(item, query) for item in items]

    def search_users(self, query: str) -> list[Candidate]:
        items = self._search("users", query)
        return [self._user_to_candidate(item, query) for item in items]

    def list_org_repos(self, org: str) -> list[Candidate]:
        items = self._paginate(f"/api/v4/groups/{quote(org, safe='')}/projects", {})
        return [self._project_to_candidate(item, f"group:{org}") for item in items]

    def list_user_repos(self, username: str) -> list[Candidate]:
        user_id = self._resolve_user_id(username)
        if user_id is None:
            return []
        items = self._paginate(f"/api/v4/users/{user_id}/projects", {})
        return [self._project_to_candidate(item, f"user:{username}") for item in items]

    # -- HTTP plumbing ---------------------------------------------------

    def _headers(self, token: str | None) -> dict[str, str]:
        return {"PRIVATE-TOKEN": token} if token else {}

    def _request(self, method: str, path: str, params: dict[str, Any]) -> httpx.Response | None:
        for attempt in range(MAX_RETRIES):
            handle = self.pool.acquire()
            response = self.client.request(
                method, f"{self.base_url}{path}", params=params, headers=self._headers(handle.token)
            )

            remaining = response.headers.get("RateLimit-Remaining")
            reset = response.headers.get("RateLimit-Reset")
            self.pool.report(
                handle,
                remaining=int(remaining) if remaining is not None else None,
                reset_at=float(reset) if reset is not None else None,
            )

            if response.status_code == 404:
                return None

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                if retry_after:
                    wait = float(retry_after)
                elif remaining == "0" and reset:
                    wait = max(float(reset) - time.time(), 1.0)
                else:
                    wait = UNKNOWN_LIMIT_BACKOFF * (attempt + 1)
                logger.warning(
                    "Rate limited on %s (attempt %d/%d), token cooling down for ~%.0fs",
                    path,
                    attempt + 1,
                    MAX_RETRIES,
                    wait,
                )
                self.pool.cooldown(handle, wait)
                continue

            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                logger.error("GitLab request failed (%s) on %s: %s", response.status_code, path, exc)
                return None
            return response

        logger.error("Giving up on %s after %d retries due to rate limiting", path, MAX_RETRIES)
        return None

    def _search(self, scope: str, query: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            response = self._request(
                "GET", "/api/v4/search", {"scope": scope, "search": query, "per_page": PER_PAGE, "page": page}
            )
            if response is None:
                break
            page_items = response.json()
            if not isinstance(page_items, list):
                break
            items.extend(page_items)
            if len(page_items) < PER_PAGE:
                break
        return items

    def _paginate(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            response = self._request("GET", path, {**params, "per_page": PER_PAGE, "page": page})
            if response is None:
                break
            page_items = response.json()
            if not isinstance(page_items, list):
                break
            items.extend(page_items)
            if len(page_items) < PER_PAGE:
                break
        return items

    def _resolve_user_id(self, username: str) -> int | None:
        response = self._request("GET", "/api/v4/users", {"username": username})
        if response is None:
            return None
        matches = response.json()
        if not isinstance(matches, list) or not matches:
            return None
        return matches[0].get("id")

    def _get_project(self, project_id: int) -> dict[str, Any] | None:
        if project_id in self._project_cache:
            return self._project_cache[project_id]
        response = self._request("GET", f"/api/v4/projects/{project_id}", {})
        project = response.json() if response is not None else None
        self._project_cache[project_id] = project
        return project

    # -- normalization ---------------------------------------------------

    def _project_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        namespace = item.get("namespace") or {}
        return Candidate(
            provider=self.name,
            kind="repo",
            external_id=str(item["id"]),
            display_name=item.get("path_with_namespace", ""),
            url=item.get("web_url", ""),
            owner_login=namespace.get("path"),
            description=item.get("description"),
            matched_query=matched_query,
        )

    def _user_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        return Candidate(
            provider=self.name,
            kind="user",
            external_id=str(item["id"]),
            display_name=item.get("username", ""),
            url=item.get("web_url", ""),
            owner_login=item.get("username"),
            description=None,
            matched_query=matched_query,
        )

    def _blob_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        project_id = item.get("project_id")
        project = self._get_project(project_id) if project_id is not None else None
        project = project or {}
        namespace = project.get("namespace") or {}
        return Candidate(
            provider=self.name,
            kind="repo",
            external_id=str(project_id or ""),
            display_name=project.get("path_with_namespace", ""),
            url=project.get("web_url", ""),
            owner_login=namespace.get("path"),
            description=None,
            matched_query=matched_query,
            evidence_snippet=item.get("data"),
        )
