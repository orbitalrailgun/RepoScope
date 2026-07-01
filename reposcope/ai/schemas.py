from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class QueryExpansion(BaseModel):
    terms: list[str] = Field(default_factory=list)


class TriageVerdict(BaseModel):
    candidate_id: int
    confidence: float = Field(ge=0.0, le=1.0)
    category: Literal["true_positive", "false_positive", "needs_review"]
    reason: str


class TriageBatch(BaseModel):
    verdicts: list[TriageVerdict] = Field(default_factory=list)
