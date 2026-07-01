from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from reposcope.providers.base import Candidate, SourceProvider
from reposcope.query.generator import SearchIntent
from reposcope.ratelimit.token_pool import TokenPool, TokenStateStore

logger = logging.getLogger(__name__)

API_VERSION = "2022-11-28"
DEFAULT_BASE_URL = "https://api.github.com"
PER_PAGE = 100
MAX_PAGES = 3
MAX_RETRIES = 4
UNKNOWN_LIMIT_BACKOFF = 60.0


class GitHubProvider(SourceProvider):
    name = "github"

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

    def close(self) -> None:
        self.client.close()

    # -- public API ----------------------------------------------------

    def render_query(self, intent: SearchIntent) -> str:
        if intent.kind == "code":
            return f'"{intent.term}" {intent.keyword}' if intent.keyword else f'"{intent.term}"'
        if intent.kind == "repositories":
            return f'"{intent.term}" in:name,description,readme'
        return f'"{intent.term}" in:bio'

    def search_code(self, query: str) -> list[Candidate]:
        if self.pool.is_anonymous:
            logger.warning("Skipping code search (GitHub requires authentication for it): %s", query)
            return []
        items = self._search("/search/code", query)
        return [self._code_result_to_candidate(item, query) for item in items]

    def search_repositories(self, query: str) -> list[Candidate]:
        items = self._search("/search/repositories", query)
        return [self._repo_to_candidate(item, query) for item in items]

    def search_users(self, query: str) -> list[Candidate]:
        items = self._search("/search/users", query)
        return [self._user_to_candidate(item, query) for item in items]

    def list_org_repos(self, org: str) -> list[Candidate]:
        items = self._paginate(f"/orgs/{org}/repos", {"type": "public"})
        return [self._repo_to_candidate(item, f"org:{org}") for item in items]

    def list_user_repos(self, username: str) -> list[Candidate]:
        items = self._paginate(f"/users/{username}/repos", {"type": "owner"})
        return [self._repo_to_candidate(item, f"user:{username}") for item in items]

    # -- HTTP plumbing ---------------------------------------------------

    def _headers(self, token: str | None) -> dict[str, str]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(self, method: str, path: str, params: dict[str, Any]) -> httpx.Response | None:
        for attempt in range(MAX_RETRIES):
            handle = self.pool.acquire()
            response = self.client.request(
                method, f"{self.base_url}{path}", params=params, headers=self._headers(handle.token)
            )

            remaining = response.headers.get("X-RateLimit-Remaining")
            reset = response.headers.get("X-RateLimit-Reset")
            self.pool.report(
                handle,
                remaining=int(remaining) if remaining is not None else None,
                reset_at=float(reset) if reset is not None else None,
            )

            if response.status_code == 404:
                return None

            if response.status_code in (403, 429):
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
                logger.error("GitHub request failed (%s) on %s: %s", response.status_code, path, exc)
                return None
            return response

        logger.error("Giving up on %s after %d retries due to rate limiting", path, MAX_RETRIES)
        return None

    def _search(self, path: str, query: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            response = self._request("GET", path, {"q": query, "per_page": PER_PAGE, "page": page})
            if response is None:
                break
            page_items = response.json().get("items", [])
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

    # -- normalization ---------------------------------------------------

    def _repo_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        owner = item.get("owner") or {}
        return Candidate(
            provider=self.name,
            kind="repo",
            external_id=str(item["id"]),
            display_name=item.get("full_name", ""),
            url=item.get("html_url", ""),
            owner_login=owner.get("login"),
            description=item.get("description"),
            matched_query=matched_query,
        )

    def _user_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        return Candidate(
            provider=self.name,
            kind="user",
            external_id=str(item["id"]),
            display_name=item.get("login", ""),
            url=item.get("html_url", ""),
            owner_login=item.get("login"),
            description=None,
            matched_query=matched_query,
        )

    def _code_result_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        repo = item.get("repository") or {}
        owner = repo.get("owner") or {}
        text_matches = item.get("text_matches") or []
        snippet = text_matches[0].get("fragment") if text_matches else None
        return Candidate(
            provider=self.name,
            kind="repo",
            external_id=str(repo.get("id", "")),
            display_name=repo.get("full_name", ""),
            url=repo.get("html_url", ""),
            owner_login=owner.get("login"),
            description=None,
            matched_query=matched_query,
            evidence_snippet=snippet,
        )
