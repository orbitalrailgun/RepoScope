import httpx

from reposcope.providers.gitlab import GitLabProvider
from reposcope.query.generator import SearchIntent

PROJECT_SEARCH_RESPONSE = [
    {
        "id": 7,
        "path_with_namespace": "acme-corp/leaky-repo",
        "web_url": "https://gitlab.com/acme-corp/leaky-repo",
        "description": "oops",
        "namespace": {"path": "acme-corp"},
    }
]

BLOB_SEARCH_RESPONSE = [{"project_id": 7, "data": "password = 'x'", "path": "config.py"}]

PROJECT_DETAIL_RESPONSE = PROJECT_SEARCH_RESPONSE[0]


def _client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)


def test_render_query_combines_term_and_keyword():
    provider = GitLabProvider(client=_client_for(lambda r: httpx.Response(200, json=[])))
    query = provider.render_query(SearchIntent(kind="code", term="acme.com", keyword="password", priority=1))
    assert query == "acme.com password"

    query = provider.render_query(SearchIntent(kind="repositories", term="Acme Corp", keyword=None, priority=4))
    assert query == "Acme Corp"


def test_search_repositories_normalizes_result():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["scope"] == "projects"
        return httpx.Response(200, json=PROJECT_SEARCH_RESPONSE, headers={"RateLimit-Remaining": "599"})

    provider = GitLabProvider(tokens=["tok"], client=_client_for(handler))
    results = provider.search_repositories("acme")

    assert len(results) == 1
    assert results[0].owner_login == "acme-corp"
    assert results[0].url == "https://gitlab.com/acme-corp/leaky-repo"


def test_search_code_resolves_project_details():
    calls = {"search": 0, "project": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v4/search":
            calls["search"] += 1
            return httpx.Response(200, json=BLOB_SEARCH_RESPONSE)
        if request.url.path == "/api/v4/projects/7":
            calls["project"] += 1
            return httpx.Response(200, json=PROJECT_DETAIL_RESPONSE)
        raise AssertionError(f"unexpected path {request.url.path}")

    provider = GitLabProvider(tokens=["tok"], client=_client_for(handler))
    results = provider.search_code("password")

    assert calls["project"] == 1  # resolved once, not once per blob hit
    assert len(results) == 1
    assert results[0].url == "https://gitlab.com/acme-corp/leaky-repo"
    assert results[0].evidence_snippet == "password = 'x'"


def test_list_org_repos_returns_empty_on_404():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    provider = GitLabProvider(client=_client_for(handler))
    assert provider.list_org_repos("no-such-group") == []


def test_list_user_repos_resolves_user_id_first():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v4/users":
            assert request.url.params["username"] == "octocat"
            return httpx.Response(200, json=[{"id": 42, "username": "octocat"}])
        if request.url.path == "/api/v4/users/42/projects":
            return httpx.Response(200, json=PROJECT_SEARCH_RESPONSE)
        raise AssertionError(f"unexpected path {request.url.path}")

    provider = GitLabProvider(client=_client_for(handler))
    results = provider.list_user_repos("octocat")
    assert len(results) == 1
