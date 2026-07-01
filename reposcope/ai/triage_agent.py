from __future__ import annotations

import logging

from reposcope.ai.llm_client import LLMClient
from reposcope.ai.schemas import TriageBatch
from reposcope.profile import CompanyProfile
from reposcope.storage.models import Candidate

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are helping a security analyst triage candidate repositories/accounts found during an "
    "authorized defensive OSINT scan for a specific company. For each candidate, judge whether it "
    "plausibly belongs to or is operated by that company, based only on the public metadata given "
    "(name, owner, description, URL) - no file contents or secrets are provided or should be "
    "assumed. Respond with strict JSON matching this schema: "
    '{"verdicts": [{"candidate_id": <int>, "confidence": <0.0-1.0>, '
    '"category": "true_positive"|"false_positive"|"needs_review", "reason": "<short reason>"}, ...]}, '
    "with exactly one verdict per candidate given."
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
        f"- candidate_id={candidate.id} provider={candidate.provider} kind={candidate.kind} "
        f"name={candidate.display_name!r} owner={candidate.owner_login!r} "
        f"description={candidate.description!r} url={candidate.url}"
    )


def triage_candidates(
    profile: CompanyProfile,
    candidates: list[Candidate],
    llm_client: LLMClient,
    *,
    batch_size: int = 20,
    max_candidates: int = 100,
) -> dict[int, tuple[float, str, str]]:
    """Score candidates for relevance. Returns {candidate_id: (confidence, category, reason)}
    for whichever candidates got scored; candidates the LLM couldn't score (failed batch) or
    that were beyond max_candidates are simply absent from the result, not defaulted to anything.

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
    for i in range(0, len(remaining), batch_size):
        batch = remaining[i : i + batch_size]
        user_prompt = context + "\n\nCandidates:\n" + "\n".join(_candidate_context(c) for c in batch)

        result = llm_client.complete_json(_SYSTEM_PROMPT, user_prompt, TriageBatch)
        if result is None:
            logger.warning("AI triage failed for a batch of %d candidates, leaving them unscored", len(batch))
            continue

        valid_ids = {c.id for c in batch}
        for verdict in result.verdicts:
            if verdict.candidate_id in valid_ids:
                verdicts[verdict.candidate_id] = (verdict.confidence, verdict.category, verdict.reason)

    return verdicts
