from __future__ import annotations

import json
import logging
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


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

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> T | None:
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
        except Exception as exc:  # noqa: BLE001 - any transport/API failure should degrade, not crash
            logger.warning("LLM call to %s failed: %s", self.model, exc)
            return None

        content = response.choices[0].message.content if response.choices else None
        if not content:
            logger.warning("LLM returned an empty response")
            return None

        try:
            return schema.model_validate(json.loads(content))
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("LLM response failed schema validation: %s", exc)
            return None
