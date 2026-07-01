import httpx

from reposcope.providers.bitbucket import BitbucketProvider

REPO_LIST_RESPONSE = {
    "values": [
        {
            "uuid": "{abc-123}",
            "full_name": "acme-corp/leaky-repo",
            "description": "oops",
            "workspace": {"slug": "acme-corp"},
            "links": {"html": {"href": "https://bitbucket.org/acme-corp/leaky-repo"}},
        }
    ],
    "next": None,
}


def _client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)


def test_search_methods_are_unsupported_and_return_empty():
    provider = BitbucketProvider(client=_client_for(lambda r: (_ for _ in ()).throw(AssertionError("no network call expected"))))
    assert provider.search_code("acme.com password") == []
    assert provider.search_repositories("Acme Corp") == []
    assert provider.search_users("acme.com") == []


def test_list_org_repos_normalizes_result():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/2.0/repositories/acme-corp"
        return httpx.Response(200, json=REPO_LIST_RESPONSE)

    provider = BitbucketProvider(username="bot", app_passwords=["pw"], client=_client_for(handler))
    results = provider.list_org_repos("acme-corp")

    assert len(results) == 1
    assert results[0].owner_login == "acme-corp"
    assert results[0].url == "https://bitbucket.org/acme-corp/leaky-repo"
    assert results[0].external_id == "{abc-123}"


def test_list_user_repos_returns_empty_on_404():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    provider = BitbucketProvider(client=_client_for(handler))
    assert provider.list_user_repos("does-not-exist") == []
