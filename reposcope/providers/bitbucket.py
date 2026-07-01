from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from reposcope.providers.base import Candidate, SourceProvider
from reposcope.query.generator import SearchIntent
from reposcope.ratelimit.token_pool import TokenPool, TokenStateStore

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.bitbucket.org/2.0"
PAGE_LEN = 100
MAX_PAGES = 3
MAX_RETRIES = 4
UNKNOWN_LIMIT_BACKOFF = 60.0


class BitbucketProvider(SourceProvider):
    """Bitbucket Cloud's REST API has no public code/repository/user search endpoint
    (unlike GitHub and GitLab), so search_code/search_repositories/search_users are
    no-ops here - only direct workspace/user repository listing is supported.

    A user's "personal workspace" slug is approximated as their username, which is
    usually but not always correct.
    """

    name = "bitbucket"

    def __init__(
        self,
        username: str = "",
        app_passwords: list[str] | None = None,
        base_url: str = DEFAULT_BASE_URL,
        client: httpx.Client | None = None,
        state_store: TokenStateStore | None = None,
    ) -> None:
        self.username = username
        self.pool = TokenPool(app_passwords or [], provider=self.name, state_store=state_store)
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=30.0)

    def close(self) -> None:
        self.client.close()

    # -- public API ----------------------------------------------------

    def render_query(self, intent: SearchIntent) -> str:
        return intent.term

    def search_code(self, query: str) -> list[Candidate]:
        logger.warning("Bitbucket Cloud has no public code search API; skipping: %s", query)
        return []

    def search_repositories(self, query: str) -> list[Candidate]:
        logger.warning("Bitbucket Cloud has no public repository search API; skipping: %s", query)
        return []

    def search_users(self, query: str) -> list[Candidate]:
        logger.warning("Bitbucket Cloud has no public user search API; skipping: %s", query)
        return []

    def list_org_repos(self, org: str) -> list[Candidate]:
        items = self._paginate(f"/repositories/{org}")
        return [self._repo_to_candidate(item, f"workspace:{org}") for item in items]

    def list_user_repos(self, username: str) -> list[Candidate]:
        items = self._paginate(f"/repositories/{username}")
        return [self._repo_to_candidate(item, f"user:{username}") for item in items]

    # -- HTTP plumbing ---------------------------------------------------

    def _auth(self, app_password: str | None) -> httpx.BasicAuth | None:
        if app_password and self.username:
            return httpx.BasicAuth(self.username, app_password)
        return None

    def _request(self, method: str, path: str, params: dict[str, Any]) -> httpx.Response | None:
        for attempt in range(MAX_RETRIES):
            handle = self.pool.acquire()
            response = self.client.request(
                method, f"{self.base_url}{path}", params=params, auth=self._auth(handle.token)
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
                logger.error("Bitbucket request failed (%s) on %s: %s", response.status_code, path, exc)
                return None
            return response

        logger.error("Giving up on %s after %d retries due to rate limiting", path, MAX_RETRIES)
        return None

    def _paginate(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            response = self._request("GET", path, {"pagelen": PAGE_LEN, "page": page})
            if response is None:
                break
            payload = response.json()
            page_items = payload.get("values", [])
            items.extend(page_items)
            if not payload.get("next") or len(page_items) < PAGE_LEN:
                break
        return items

    # -- normalization ---------------------------------------------------

    def _repo_to_candidate(self, item: dict[str, Any], matched_query: str) -> Candidate:
        workspace = item.get("workspace") or {}
        full_name = item.get("full_name", "")
        return Candidate(
            provider=self.name,
            kind="repo",
            external_id=item.get("uuid", full_name),
            display_name=full_name,
            url=(item.get("links") or {}).get("html", {}).get("href", ""),
            owner_login=workspace.get("slug") or (full_name.split("/")[0] if full_name else None),
            description=item.get("description"),
            matched_query=matched_query,
        )
