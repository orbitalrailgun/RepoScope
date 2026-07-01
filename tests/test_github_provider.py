import httpx

from reposcope.providers.github import GitHubProvider

REPO_SEARCH_RESPONSE = {
    "items": [
        {
            "id": 42,
            "full_name": "acme-corp/leaky-repo",
            "html_url": "https://github.com/acme-corp/leaky-repo",
            "description": "oops",
            "owner": {"login": "acme-corp"},
        }
    ]
}


def _client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)


def test_search_repositories_normalizes_result():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/search/repositories"
        return httpx.Response(200, json=REPO_SEARCH_RESPONSE, headers={"X-RateLimit-Remaining": "29"})

    provider = GitHubProvider(tokens=["tok"], client=_client_for(handler))
    results = provider.search_repositories('"acme.com" in:name,description,readme')

    assert len(results) == 1
    candidate = results[0]
    assert candidate.provider == "github"
    assert candidate.kind == "repo"
    assert candidate.external_id == "42"
    assert candidate.owner_login == "acme-corp"


def test_code_search_skipped_when_anonymous():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("anonymous code search must not hit the network")

    provider = GitHubProvider(tokens=[], client=_client_for(handler))
    assert provider.search_code('"acme.com" password') == []


def test_list_org_repos_returns_empty_on_404():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, headers={"X-RateLimit-Remaining": "59"})

    provider = GitHubProvider(tokens=[], client=_client_for(handler))
    assert provider.list_org_repos("does-not-exist") == []


def test_retries_after_secondary_rate_limit_then_succeeds():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(403, headers={"Retry-After": "0"})
        return httpx.Response(200, json=REPO_SEARCH_RESPONSE, headers={"X-RateLimit-Remaining": "10"})

    provider = GitHubProvider(tokens=["tok"], client=_client_for(handler))
    results = provider.search_repositories("acme")

    assert calls["count"] == 2
    assert len(results) == 1
