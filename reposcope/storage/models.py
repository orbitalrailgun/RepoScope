from __future__ import annotations

import datetime as dt

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ScanRun(Base):
    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_name: Mapped[str] = mapped_column(String(255))
    provider: Mapped[str] = mapped_column(String(32), default="github")
    started_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    queries_run: Mapped[int] = mapped_column(Integer, default=0)

    evidences: Mapped[list["Evidence"]] = relationship(back_populates="scan_run")


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (UniqueConstraint("provider", "kind", "external_id", name="uq_candidate_identity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000))
    owner_login: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    times_seen: Mapped[int] = mapped_column(Integer, default=1)

    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    triage_category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    triage_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    evidences: Mapped[list["Evidence"]] = relationship(back_populates="candidate")


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"))
    scan_run_id: Mapped[int] = mapped_column(ForeignKey("scan_runs.id"))
    matched_query: Mapped[str] = mapped_column(Text)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())

    candidate: Mapped["Candidate"] = relationship(back_populates="evidences")
    scan_run: Mapped["ScanRun"] = relationship(back_populates="evidences")


class RateLimitState(Base):
    """Persists token-bucket state across CLI invocations so a fresh process doesn't
    hammer a provider that a previous run already learned is rate-limited."""

    __tablename__ = "rate_limit_state"
    __table_args__ = (UniqueConstraint("provider", "token_fingerprint", name="uq_rate_limit_identity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    token_fingerprint: Mapped[str] = mapped_column(String(64))  # hash, never the raw token
    remaining: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reset_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    cooldown_until: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class QueryCache(Base):
    __tablename__ = "query_cache"
    __table_args__ = (UniqueConstraint("provider", "cache_key", name="uq_query_cache_identity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    cache_key: Mapped[str] = mapped_column(String(500))
    payload_json: Mapped[str] = mapped_column(Text)
    cached_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
