from __future__ import annotations

from pathlib import Path

import yaml

from reposcope.profile.schema import CompanyProfile


class ProfileLoadError(ValueError):
    pass


def load_profile(path: Path | str) -> CompanyProfile:
    path = Path(path)
    if not path.is_file():
        raise ProfileLoadError(f"profile file not found: {path}")

    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)

    if not isinstance(raw, dict):
        raise ProfileLoadError(f"profile file must contain a YAML mapping: {path}")

    data = raw.get("company", raw)
    return CompanyProfile.model_validate(data)
