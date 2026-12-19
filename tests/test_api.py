"""API behaviour and access control."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.api.api import create_app
from backend.events import events


@pytest.fixture
def client(env, monkeypatch):
    monkeypatch.setenv("OMNISORT_TOKEN", "secret")
    client = TestClient(create_app(env[0]), base_url="http://127.0.0.1", headers={"X-OmniSort-Token": "secret"})
    with client:
        yield client, *env


@pytest.mark.parametrize("headers", [
    {"X-OmniSort-Token": "wrong"}, {"X-OmniSort-Token": ""}, {"Host": "evil.example"},
    {"Origin": "https://evil.example"}, {"Origin": "null"}])
def test_requests_are_refused(client, headers):
    assert client[0].get("/api/files", headers=headers).status_code == 403


def test_websocket_needs_the_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client[0].websocket_connect("/ws", headers={"X-OmniSort-Token": "no", "Host": "127.0.0.1"}) as ws:
            ws.receive_json()


def test_every_websocket_client_gets_events(client):
    c = client[0]
    host = {"Host": "127.0.0.1"}
    with c.websocket_connect("/ws", headers=host) as one, c.websocket_connect("/ws", headers=host) as two:
        while len(events._subscribers) < 2:
            pass
        events.publish({"type": "hello"})
        assert one.receive_json() == two.receive_json() == {"type": "hello"}


def test_files_search_change_and_undo(client):
    c, watcher, watch, out = client
    (watch / "a.txt").write_text("quarterly revenue numbers")
    watcher._process_file(str(watch / "a.txt"))
    row = c.get("/api/files").json()[0]
    assert "embedding" not in row
    assert len(c.get("/api/files", params={"folder": "reports"}).json()) == 1
    assert c.get("/api/files", params={"folder": "Nope"}).json() == []
    (watch / "b.txt").write_text("garden tomato planting")
    watcher._process_file(str(watch / "b.txt"))
    hits = c.get("/api/search", params={"q": "quarterly revenue"}).json()
    assert len(hits) == 1  # Unrelated files are left out.
    hit = hits[0]
    assert hit["filename"] == "a.txt" and "embedding" not in hit and hit["score"] > 0
    assert c.post(f"/api/files/{row['id']}/folder", json={"folder": "Finance"}).status_code == 200
    assert (out / "Finance" / "a.txt").exists()
    assert c.post(f"/api/files/{row['id']}/folder", json={"folder": "../.."}).status_code == 400 or \
        not (out.parent.parent / "a.txt").exists()
    assert c.post("/api/undo", json={"file_ids": [row["id"]]}).json()["restored"] == 1
    assert (watch / "a.txt").exists()


def test_review_only_touches_parked_files(client, tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("x")
    response = client[0].post("/api/review/resolve", json={"path": str(victim), "folder": "X"})
    assert response.status_code == 404 and victim.exists()


def test_settings_are_checked(client):
    c, _, watch, out = client
    out.mkdir()
    assert c.put("/api/settings", json={"watch_folders": [str(out)]}).status_code == 400
    assert c.put("/api/settings", json={"watch_folders": ["/no/such"]}).status_code == 400
    assert c.put("/api/settings", json={"setup_complete": False}).status_code == 422
    assert c.put("/api/settings", json={"instructions": ["Keep tax together"]}).json()["instructions"] == ["Keep tax together"]
