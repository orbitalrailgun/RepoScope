from __future__ import annotations

import logging

from rich.progress import track

from reposcope.ai.llm_client import LLMClient
from reposcope.ai.schemas import TriageBatch
from reposcope.profile import CompanyProfile
from reposcope.storage.models import Candidate

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are helping a security analyst triage a candidate repository/account found during an "
    "authorized defensive OSINT scan for a specific company. Judge whether it plausibly belongs "
    "to or is operated by that company, based only on the public metadata given (name, owner, "
    "description, URL) - no file contents or secrets are provided or should be assumed. Respond "
    "with strict JSON matching this schema: "
    '{"verdicts": [{"candidate_id": <int>, "confidence": <0.0-1.0>, '
    '"category": "true_positive"|"false_positive"|"needs_review", "reason": "<reason, 10 words max>"}]}, '
    "with exactly one verdict for the one candidate given. Keep the reason short. Do not show your "
    "reasoning or thinking process - respond with the final JSON only, nothing else."
)


def _profile_context(profile: CompanyProfile) -> str:
    """Company-level signals only - see guardrail note on triage_candidates()."""
    return (
        f"Company name: {profile.name or '(none)'}\n"
        f"Known aliases: {', '.join(profile.aliases) or '(none)'}\n"
        f"Brands/products: {', '.join(profile.brands) or '(none)'}\n"
        f"Domains: {', '.join(profile.domains) or '(none)'}\n"
        f"Terms that are ambiguous/common words (treat lone mentions of these with caution): "
        f"{', '.join(profile.exclude_keywords) or '(none)'}"
    )


def _candidate_context(candidate: Candidate) -> str:
    return (
        f"candidate_id={candidate.id} provider={candidate.provider} kind={candidate.kind} "
        f"name={candidate.display_name!r} owner={candidate.owner_login!r} "
        f"description={candidate.description!r} url={candidate.url}"
    )


def _score_one(
    context: str, candidate: Candidate, llm_client: LLMClient, max_retries: int, max_tokens: int | None
) -> tuple[float, str, str] | None:
    user_prompt = context + "\n\nCandidate:\n" + _candidate_context(candidate)

    for attempt in range(1, max_retries + 1):
        result = llm_client.complete_json(_SYSTEM_PROMPT, user_prompt, TriageBatch, max_tokens=max_tokens)

        if result is not None:
            for verdict in result.verdicts:
                if verdict.candidate_id == candidate.id:
                    return (verdict.confidence, verdict.category, verdict.reason)
            logger.warning(
                "AI triage attempt %d/%d for candidate_id=%d returned no matching verdict",
                attempt,
                max_retries,
                candidate.id,
            )
        else:
            logger.warning("AI triage attempt %d/%d failed for candidate_id=%d", attempt, max_retries, candidate.id)

    logger.warning("Giving up on candidate_id=%d after %d attempts", candidate.id, max_retries)
    return None


def triage_candidates(
    profile: CompanyProfile,
    candidates: list[Candidate],
    llm_client: LLMClient,
    *,
    max_candidates: int = 100,
    max_retries: int = 5,
    max_tokens: int | None = 128000,
    show_progress: bool = True,
) -> dict[int, tuple[float, str, str]]:
    """Score candidates for relevance, one LLM call per candidate. Returns
    {candidate_id: (confidence, category, reason)} for whichever candidates got scored;
    candidates the LLM couldn't score even after max_retries attempts, or that were beyond
    max_candidates, are simply absent from the result, not defaulted to anything.

    max_tokens defaults to a generous explicit number rather than None: leaving max_tokens
    unset does NOT mean "unlimited" on most OpenAI-compatible gateways - they fall back to
    their own conservative default in that case, which can still truncate a "reasoning" model
    that emits a lot of chain-of-thought before its final JSON. Pass None only if your
    provider genuinely has no usable default and errors out on an explicit value.

    Guardrail: never sends profile.employees (usernames/emails/names) to the LLM, and never
    sends evidence_snippet (which can contain fragments of an actual leaked secret) - only
    public repo/account metadata and company-level identity signals. A candidate whose owner
    matches a known employee username or known org account is resolved deterministically in
    Python instead of asking the LLM, which is both cheaper (fewer LLM calls) and keeps
    employee-identifying data out of any prompt, cloud or local.
    """
    verdicts: dict[int, tuple[float, str, str]] = {}

    known_owners = {u.lower() for emp in profile.employees for u in emp.usernames}
    known_owners |= {
        o.lower()
        for o in [*profile.known_orgs.github, *profile.known_orgs.gitlab, *profile.known_orgs.bitbucket]
    }

    remaining: list[Candidate] = []
    for candidate in candidates:
        owner = (candidate.owner_login or "").lower()
        if owner and owner in known_owners:
            verdicts[candidate.id] = (1.0, "true_positive", f"Owner '{candidate.owner_login}' matches a known account in the company profile.")
        else:
            remaining.append(candidate)

    if len(remaining) > max_candidates:
        logger.warning(
            "AI triage capped at %d candidates (had %d after deterministic matches); the rest are left unscored",
            max_candidates,
            len(remaining),
        )
        remaining = remaining[:max_candidates]

    context = _profile_context(profile)
    iterator = track(remaining, description="AI triage", total=len(remaining)) if show_progress else remaining

    for candidate in iterator:
        result = _score_one(context, candidate, llm_client, max_retries, max_tokens)
        if result is not None:
            verdicts[candidate.id] = result

    return verdicts
