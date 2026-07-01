from __future__ import annotations

from sqlalchemy.orm import Session

from reposcope.storage.repository import get_rate_limit_state, upsert_rate_limit_state


class SqlTokenStateStore:
    """TokenStateStore backed by the same database as the rest of RepoScope's storage."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def load(self, provider: str, token_fingerprint: str) -> tuple[int | None, float | None, float] | None:
        row = get_rate_limit_state(self.session, provider, token_fingerprint)
        if row is None:
            return None
        return row.remaining, row.reset_at, row.cooldown_until

    def save(
        self,
        provider: str,
        token_fingerprint: str,
        *,
        remaining: int | None,
        reset_at: float | None,
        cooldown_until: float,
    ) -> None:
        upsert_rate_limit_state(
            self.session,
            provider,
            token_fingerprint,
            remaining=remaining,
            reset_at=reset_at,
            cooldown_until=cooldown_until,
        )
