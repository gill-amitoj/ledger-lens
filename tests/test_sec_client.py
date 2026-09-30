"""Tests for sec_client. A fake requests.get is used, so these never hit the network."""

import json

import pytest

from src import sec_client


class FakeResponse:
    def __init__(self, status_code, data=None, headers=None):
        self.status_code = status_code
        self._data = data
        self.headers = headers or {}

    def json(self):
        return self._data

    @property
    def content(self):
        return str(self._data).encode()


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    """Set a User-Agent, don't read the real .env, and skip real sleeps."""
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setattr(sec_client, "load_dotenv", lambda: None)
    monkeypatch.setattr(sec_client.time, "sleep", lambda seconds: None)


def fake_get_returning(responses, calls):
    """Build a fake requests.get that returns the given responses in order."""
    def fake_get(url, headers, timeout):
        calls.append(headers)
        return responses[len(calls) - 1]
    return fake_get


def test_missing_user_agent_is_refused(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT")
    with pytest.raises(RuntimeError, match="SEC_USER_AGENT"):
        sec_client.get_user_agent()


def test_cache_hit_does_not_call_network(monkeypatch, tmp_path):
    cache_file = tmp_path / "cached.json"
    cache_file.write_text(json.dumps({"from": "cache"}))

    def fail_if_called(*args, **kwargs):
        raise AssertionError("network should not be used on a cache hit")
    monkeypatch.setattr(sec_client.requests, "get", fail_if_called)

    assert sec_client.fetch_json("https://example.test", cache_file) == {"from": "cache"}


def test_download_sends_user_agent_and_saves_cache(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(sec_client.requests, "get",
                        fake_get_returning([FakeResponse(200, {"a": 1})], calls))
    cache_file = tmp_path / "sub" / "new.json"

    assert sec_client.fetch_json("https://example.test", cache_file) == {"a": 1}
    assert calls[0]["User-Agent"] == "Test User test@example.com"
    assert json.loads(cache_file.read_text()) == {"a": 1}


def test_retries_on_503_then_succeeds(monkeypatch, tmp_path):
    calls = []
    responses = [FakeResponse(503), FakeResponse(429), FakeResponse(200, {"ok": True})]
    monkeypatch.setattr(sec_client.requests, "get", fake_get_returning(responses, calls))

    assert sec_client.fetch_json("https://example.test", tmp_path / "x.json") == {"ok": True}
    assert len(calls) == 3


def test_gives_up_after_max_retries(monkeypatch, tmp_path):
    calls = []
    responses = [FakeResponse(429)] * 10
    monkeypatch.setattr(sec_client.requests, "get", fake_get_returning(responses, calls))
    cache_file = tmp_path / "x.json"

    assert sec_client.fetch_json("https://example.test", cache_file) is None
    assert len(calls) == 1 + sec_client.MAX_RETRIES
    assert not cache_file.exists()


def test_404_is_not_retried(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(sec_client.requests, "get",
                        fake_get_returning([FakeResponse(404)] * 5, calls))

    assert sec_client.fetch_json("https://example.test", tmp_path / "x.json") is None
    assert len(calls) == 1


def test_refresh_redownloads_even_if_cached(monkeypatch, tmp_path):
    cache_file = tmp_path / "x.json"
    cache_file.write_text(json.dumps({"version": "old"}))
    calls = []
    monkeypatch.setattr(sec_client.requests, "get",
                        fake_get_returning([FakeResponse(200, {"version": "new"})], calls))

    assert sec_client.fetch_json("https://example.test", cache_file, refresh=True) == {"version": "new"}
    assert json.loads(cache_file.read_text()) == {"version": "new"}


def test_stats_count_requests_and_cache_hits(monkeypatch, tmp_path):
    before = dict(sec_client.stats)
    calls = []
    responses = [FakeResponse(503), FakeResponse(200, {"a": 1})]
    monkeypatch.setattr(sec_client.requests, "get", fake_get_returning(responses, calls))
    cache_file = tmp_path / "x.json"

    sec_client.fetch_json("https://example.test", cache_file)   # 2 HTTP requests (1 retry)
    sec_client.fetch_json("https://example.test", cache_file)   # cache hit
    assert sec_client.stats["http_requests"] - before["http_requests"] == 2
    assert sec_client.stats["cache_hits"] - before["cache_hits"] == 1


def test_fetch_text_caches_documents(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(sec_client.requests, "get",
                        fake_get_returning([FakeResponse(200, "<html>10-K</html>")], calls))
    cache_file = tmp_path / "doc.htm"
    assert sec_client.fetch_text("https://example.test", cache_file) == "<html>10-K</html>"
    assert sec_client.fetch_text("https://example.test", cache_file) == "<html>10-K</html>"
    assert len(calls) == 1
