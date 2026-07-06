from pydantic import BaseModel

from reposcope.ai.llm_client import LLMClient


class _Echo(BaseModel):
    value: str


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content, finish_reason="stop"):
        self.message = _FakeMessage(content)
        self.finish_reason = finish_reason


class _FakeResponse:
    def __init__(self, content, finish_reason="stop"):
        self.choices = [_FakeChoice(content, finish_reason)]


def _client_with_response(content, finish_reason="stop"):
    client = LLMClient(base_url="http://localhost:11434/v1", api_key="ollama", model="test-model")
    client._client.chat.completions.create = lambda **kwargs: _FakeResponse(content, finish_reason)  # type: ignore[method-assign]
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


def test_truncated_response_still_parses_but_logs_warning(caplog):
    client = _client_with_response('{"value": "hello"}', finish_reason="length")
    with caplog.at_level("WARNING"):
        result = client.complete_json("sys", "user", _Echo)
    assert result == _Echo(value="hello")
    assert any("finish_reason=length" in r.message for r in caplog.records)


def test_max_tokens_is_forwarded_to_the_underlying_call():
    client = LLMClient(base_url="http://localhost:11434/v1", api_key="ollama", model="test-model")
    captured = {}

    def _capture(**kwargs):
        captured.update(kwargs)
        return _FakeResponse('{"value": "hello"}')

    client._client.chat.completions.create = _capture  # type: ignore[method-assign]
    client.complete_json("sys", "user", _Echo, max_tokens=42)
    assert captured["max_tokens"] == 42


def test_invalid_json_logs_raw_content_preview(caplog):
    client = _client_with_response("not json")
    with caplog.at_level("WARNING"):
        client.complete_json("sys", "user", _Echo)
    assert any("not json" in r.message for r in caplog.records)


def test_strips_markdown_code_fence_before_parsing():
    client = _client_with_response('```json\n{"value": "hello"}\n```')
    result = client.complete_json("sys", "user", _Echo)
    assert result == _Echo(value="hello")


def test_strips_bare_code_fence_without_json_language_tag():
    client = _client_with_response('```\n{"value": "hello"}\n```')
    result = client.complete_json("sys", "user", _Echo)
    assert result == _Echo(value="hello")


def test_system_prompt_instructs_no_markdown():
    client = LLMClient(base_url="http://localhost:11434/v1", api_key="ollama", model="test-model")
    captured = {}

    def _capture(**kwargs):
        captured.update(kwargs)
        return _FakeResponse('{"value": "hello"}')

    client._client.chat.completions.create = _capture  # type: ignore[method-assign]
    client.complete_json("sys", "user", _Echo)
    system_message = captured["messages"][0]["content"]
    assert "no markdown" in system_message.lower()
