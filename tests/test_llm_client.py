from pydantic import BaseModel

from reposcope.ai.llm_client import LLMClient


class _Echo(BaseModel):
    value: str


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


def _client_with_response(content):
    client = LLMClient(base_url="http://localhost:11434/v1", api_key="ollama", model="test-model")
    client._client.chat.completions.create = lambda **kwargs: _FakeResponse(content)  # type: ignore[method-assign]
    return client


def test_complete_json_parses_valid_response():
    client = _client_with_response('{"value": "hello"}')
    result = client.complete_json("sys", "user", _Echo)
    assert result == _Echo(value="hello")


def test_complete_json_returns_none_on_invalid_json():
    client = _client_with_response("not json")
    assert client.complete_json("sys", "user", _Echo) is None


def test_complete_json_returns_none_on_schema_mismatch():
    client = _client_with_response('{"wrong_field": 1}')
    assert client.complete_json("sys", "user", _Echo) is None


def test_complete_json_returns_none_on_transport_failure():
    client = LLMClient(base_url="http://localhost:11434/v1", api_key="ollama", model="test-model")

    def _raise(**kwargs):
        raise ConnectionError("no route to host")

    client._client.chat.completions.create = _raise  # type: ignore[method-assign]
    assert client.complete_json("sys", "user", _Echo) is None
