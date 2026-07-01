import pytest

from reposcope.config import Settings
from reposcope.providers.bitbucket import BitbucketProvider
from reposcope.providers.factory import build_provider
from reposcope.providers.github import GitHubProvider
from reposcope.providers.gitlab import GitLabProvider
from reposcope.storage.db import get_engine, init_db, session_scope


def test_build_provider_returns_correct_type(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    settings = Settings()

    with session_scope(engine) as session:
        assert isinstance(build_provider("github", settings, session), GitHubProvider)
        assert isinstance(build_provider("gitlab", settings, session), GitLabProvider)
        assert isinstance(build_provider("bitbucket", settings, session), BitbucketProvider)


def test_build_provider_rejects_unknown_name(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    settings = Settings()

    with session_scope(engine) as session:
        with pytest.raises(ValueError):
            build_provider("sourceforge", settings, session)
