from __future__ import annotations

import logging

from reposcope.ai.llm_client import LLMClient
from reposcope.ai.schemas import QueryExpansion
from reposcope.profile import CompanyProfile
from reposcope.query.generator import SECRET_KEYWORDS, SearchIntent

logger = logging.getLogger(__name__)

# Priority tier for AI-suggested intents: sorts after all rule-based tiers (0-5, see
# generator.py) so deterministic signals always get first claim on the query budget and
# AI-suggested terms only fill whatever's left of max_search_queries.
_AI_PRIORITY = 10

_SYSTEM_PROMPT = (
    "You are helping a security analyst build a search-term list to hunt for public code "
    "repositories that might leak secrets belonging to a specific company, as part of an "
    "authorized defensive OSINT scan. Given the company's public identity signals, suggest "
    "additional DISTINCT search terms: alternate spellings, transliterations (e.g. Cyrillic "
    "<-> Latin), common abbreviations, and plausible product/brand name variants that are NOT "
    "already listed. Do not invent people's names, usernames, or emails - company/brand-level "
    "terms only. Respond with strict JSON matching this schema: "
    '{"terms": ["term1", "term2", ...]}'
)


def generate_ai_query_terms(profile: CompanyProfile, llm_client: LLMClient, max_terms: int = 10) -> list[SearchIntent]:
    """Ask the LLM for extra company/brand-name variants and turn them into SearchIntents.

    Guardrail: the prompt only ever includes company-level identity signals (name, aliases,
    brands, domains) - never profile.employees (usernames/emails/names), regardless of
    whether the configured LLM is a cloud API or local Ollama.
    """
    user_prompt = (
        f"Company name: {profile.name or '(none)'}\n"
        f"Known aliases: {', '.join(profile.aliases) or '(none)'}\n"
        f"Brands/products: {', '.join(profile.brands) or '(none)'}\n"
        f"Domains: {', '.join(profile.domains) or '(none)'}\n"
        f"Suggest up to {max_terms} additional search terms as described."
    )

    result = llm_client.complete_json(_SYSTEM_PROMPT, user_prompt, QueryExpansion)
    if result is None:
        logger.warning("AI query expansion unavailable, continuing with rule-based terms only")
        return []

    known_terms = {t.lower() for t in [profile.name, *profile.aliases, *profile.brands] if t}
    terms = []
    for term in result.terms:
        term = term.strip()
        if term and term.lower() not in known_terms:
            terms.append(term)
    terms = terms[:max_terms]

    intents: list[SearchIntent] = []
    for term in terms:
        for keyword in SECRET_KEYWORDS:
            intents.append(SearchIntent(kind="code", term=term, keyword=keyword, priority=_AI_PRIORITY))
        intents.append(SearchIntent(kind="repositories", term=term, keyword=None, priority=_AI_PRIORITY))

    logger.info("AI query expansion suggested %d new term(s): %s", len(terms), ", ".join(terms))
    return intents
