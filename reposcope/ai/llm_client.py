from __future__ import annotations

import json
import logging
import re
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_LOGGED_CONTENT_PREVIEW_CHARS = 500

_NO_MARKDOWN_INSTRUCTION = (
    "\n\nRespond with raw JSON only - no markdown code fences (no ```), no explanation "
    "text before or after the JSON object."
)

# Some providers wrap JSON in a markdown code fence even when asked for response_format
# json_object (or when the model/gateway doesn't fully honor it). Extract the fenced
# block if present rather than failing to parse "```json\n{...}\n```" as JSON.
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _extract_json_text(content: str) -> str:
    content = content.strip()
    match = _CODE_FENCE_RE.search(content)
    return match.group(1).strip() if match else content


class LLMClient:
    """Thin wrapper over the OpenAI SDK. Works identically against an OpenAI-compatible
    cloud API or a local Ollama instance (which exposes an OpenAI-compatible /v1 endpoint)
    - only base_url/api_key/model differ, set from Settings.

    Every call degrades gracefully: on any failure (unreachable, timeout, malformed/invalid
    JSON) this returns None instead of raising, so a broken or unconfigured LLM never fails
    the underlying scan - it just means AI features are silently skipped for that call.
    """

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 60.0) -> None:
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)
        self.model = model

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T], *, max_tokens: int | None = None) -> T | None:
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt + _NO_MARKDOWN_INSTRUCTION},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0,
                **({"max_tokens": max_tokens} if max_tokens is not None else {}),
            )
        except Exception as exc:  # noqa: BLE001 - any transport/API failure should degrade, not crash
            logger.warning("LLM call to %s failed: %s", self.model, exc)
            return None

        if not response.choices:
            logger.warning("LLM returned no choices")
            return None

        choice = response.choices[0]
        content = choice.message.content

        # finish_reason == "length" means the model's output was cut off by max_tokens
        # before it finished the JSON - the most common, easy-to-miss cause of a response
        # that parses fine but is silently short a few items (e.g. missing verdicts).
        if getattr(choice, "finish_reason", None) == "length":
            logger.warning(
                "LLM response for %s was truncated (finish_reason=length) - it may be missing "
                "items; consider raising max_tokens or lowering the batch size",
                self.model,
            )

        if not content:
            logger.warning("LLM returned an empty response")
            return None

        json_text = _extract_json_text(content)
        if json_text != content.strip():
            logger.debug("Stripped a markdown code fence from the LLM response before parsing")

        try:
            return schema.model_validate(json.loads(json_text))
        except json.JSONDecodeError as exc:
            # Show the text around exc.pos, not the start of the response - for a long
            # response the syntax error (often a mid-generation cutoff) can be far past
            # the first _LOGGED_CONTENT_PREVIEW_CHARS characters, which would otherwise
            # show a misleadingly "fine-looking" prefix and hide the actual problem.
            start = max(0, exc.pos - _LOGGED_CONTENT_PREVIEW_CHARS // 2)
            end = min(len(json_text), exc.pos + _LOGGED_CONTENT_PREVIEW_CHARS // 2)
            context = ("..." if start > 0 else "") + json_text[start:end] + ("..." if end < len(json_text) else "")
            logger.warning(
                "LLM response is not valid JSON (%s at char %d of %d): %s", exc.msg, exc.pos, len(json_text), context
            )
            return None
        except ValidationError as exc:
            preview = json_text[:_LOGGED_CONTENT_PREVIEW_CHARS]
            logger.warning("LLM response failed schema validation: %s\nraw response (truncated): %s", exc, preview)
            return None
