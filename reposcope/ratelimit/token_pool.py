from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)

_MAX_SLEEP_CHUNK = 30.0


def fingerprint(token: str | None) -> str:
    """Stable, non-reversible identifier for a token, so persisted rate-limit state
    never stores the raw secret at rest."""
    if token is None:
        return "anonymous"
    return hashlib.sha256(token.encode()).hexdigest()[:16]


class TokenStateStore(Protocol):
    def load(self, provider: str, token_fingerprint: str) -> tuple[int | None, float | None, float] | None: ...

    def save(
        self, provider: str, token_fingerprint: str, *, remaining: int | None, reset_at: float | None, cooldown_until: float
    ) -> None: ...


@dataclass
class TokenHandle:
    token: str | None  # None means "anonymous"
    remaining: int | None = None
    reset_at: float | None = None
    cooldown_until: float = 0.0


class TokenPool:
    """Round-robin pool of provider tokens with per-token cooldown tracking.

    An empty token list means "anonymous mode": the pool still works, with a single
    pseudo-token of value None, so callers don't need to special-case "no tokens".

    When given a state_store, cooldown/remaining state survives across process
    restarts, so re-running the CLI right after hitting a rate limit doesn't
    immediately hammer it again.
    """

    def __init__(self, tokens: list[str], *, provider: str = "unknown", state_store: TokenStateStore | None = None) -> None:
        values: list[str | None] = list(dict.fromkeys(tokens)) if tokens else [None]
        self._provider = provider
        self._store = state_store
        self._handles: list[TokenHandle] = []
        self._fingerprints: dict[int, str] = {}

        for token in values:
            handle = TokenHandle(token=token)
            fp = fingerprint(token)
            if state_store is not None:
                loaded = state_store.load(provider, fp)
                if loaded is not None:
                    handle.remaining, handle.reset_at, handle.cooldown_until = loaded
            self._handles.append(handle)
            self._fingerprints[id(handle)] = fp

    def __len__(self) -> int:
        return len(self._handles)

    @property
    def is_anonymous(self) -> bool:
        return len(self._handles) == 1 and self._handles[0].token is None

    def acquire(self) -> TokenHandle:
        """Return the next usable token, sleeping out cooldowns if every token is on one."""
        while True:
            now = time.time()
            usable = [h for h in self._handles if h.cooldown_until <= now]
            if usable:
                usable.sort(key=lambda h: h.remaining if h.remaining is not None else float("inf"), reverse=True)
                return usable[0]

            wait = min(h.cooldown_until for h in self._handles) - now
            chunk = min(max(wait, 0.1), _MAX_SLEEP_CHUNK)
            logger.debug("All %d token(s) cooling down, sleeping %.1fs", len(self._handles), chunk)
            time.sleep(chunk)

    def report(self, handle: TokenHandle, *, remaining: int | None, reset_at: float | None) -> None:
        if remaining is not None:
            handle.remaining = remaining
        if reset_at is not None:
            handle.reset_at = reset_at
        if remaining == 0 and reset_at is not None:
            handle.cooldown_until = max(handle.cooldown_until, reset_at)
        self._persist(handle)

    def cooldown(self, handle: TokenHandle, seconds: float) -> None:
        handle.cooldown_until = max(handle.cooldown_until, time.time() + seconds)
        self._persist(handle)

    def _persist(self, handle: TokenHandle) -> None:
        if self._store is None:
            return
        self._store.save(
            self._provider,
            self._fingerprints[id(handle)],
            remaining=handle.remaining,
            reset_at=handle.reset_at,
            cooldown_until=handle.cooldown_until,
        )
