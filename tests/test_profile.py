import httpx
import pytest
from fastapi.testclient import TestClient

from job_hunt_assistant.errors import InvalidInputError
from job_hunt_assistant.fetcher import can_embed, embed_check
from job_hunt_assistant.profile import Profile
from job_hunt_assistant.web import create_app


def test_profile_round_trip(tmp_path):
    p = Profile(tmp_path / "profile.json")
    assert all(f["value"] == "" for f in p.load()["fields"])
    saved = p.save({"first_name": " Alex ", "github": "github.com/alex"}, [{"label": "LeetCode", "value": "leetcode.com/alex"}])
    values = {f["key"]: f["value"] for f in saved["fields"]}
    assert values["first_name"] == "Alex" and values["github"] == "github.com/alex"
    assert saved["custom"] == [{"label": "LeetCode", "value": "leetcode.com/alex"}]
    # Saving one field keeps the others.
    again = p.save({"phone": "123"})
    assert {f["key"]: f["value"] for f in again["fields"]}["first_name"] == "Alex" and again["custom"]
    with pytest.raises(InvalidInputError):
        p.save({"password": "x"})


def test_profile_ignores_a_broken_file(tmp_path):
    (tmp_path / "profile.json").write_text("{not json", encoding="utf-8")
    assert Profile(tmp_path / "profile.json").load()["custom"] == []


@pytest.mark.parametrize("headers,ok", [
    ({}, True),
    ({"x-frame-options": "DENY"}, False),
    ({"x-frame-options": "SAMEORIGIN"}, False),
    ({"content-security-policy": "default-src 'self'; frame-ancestors 'self'"}, False),
    ({"content-security-policy": "frame-ancestors *"}, True),
    ({"content-security-policy": "default-src 'self'"}, True),
])
def test_can_embed(headers, ok):
    assert can_embed(httpx.Headers(headers)) is ok


def test_embed_check():
    def handler(req):
        if req.url.path == "/blocked":
            return httpx.Response(200, headers={"x-frame-options": "DENY"}, html="x")
        return httpx.Response(200, html="x")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert embed_check("https://jobs.example.com/ok", client)["embeddable"] is True
    assert embed_check("https://jobs.example.com/blocked", client)["embeddable"] is False
    with pytest.raises(InvalidInputError):
        embed_check("http://127.0.0.1/admin", client)


def test_profile_endpoints(tools, tmp_path):
    client = TestClient(create_app(tools, has_api_key=False, profile_path=str(tmp_path / "p.json"),
                                   allowed_hosts={"testserver"}))
    r = client.put("/api/profile", json={"values": {"email": "a@b.com"}})
    assert {f["key"]: f["value"] for f in r.json()["fields"]}["email"] == "a@b.com"
    assert client.get("/api/profile").json()["fields"][0]["key"] == "full_name"
    assert client.put("/api/profile", json={"values": {"nope": "x"}}).status_code == 400
    assert client.get("/api/embed-check", params={"url": "http://localhost/x"}).status_code == 400
