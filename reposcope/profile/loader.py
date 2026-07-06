from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from reposcope.profile.schema import CompanyProfile


class ProfileLoadError(ValueError):
    pass


def load_profile(path: Path | str) -> CompanyProfile:
    path = Path(path)
    if not path.is_file():
        raise ProfileLoadError(f"profile file not found: {path}")

    text = path.read_text(encoding="utf-8")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProfileLoadError(f"invalid JSON in {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ProfileLoadError(f"profile file must contain a JSON object: {path}")

    data = raw.get("company", raw)
    try:
        return CompanyProfile.model_validate(data)
    except ValidationError as exc:
        raise ProfileLoadError(f"profile validation failed for {path}: {exc}") from exc
