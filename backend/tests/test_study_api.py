import csv
import io

import pytest
from fastapi.testclient import TestClient

from study_api import create_app

TOKEN = "test-token"
CONSENT = {"consent": {"version": "v1", "items": {"read": True, "adult": True, "data": True}}}


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "s.db"), export_token=TOKEN, allowed_origins=["https://study.example"])
    return TestClient(app)


def new_session(client):
    r = client.post("/api/sessions", json=CONSENT)
    assert r.status_code == 201
    s = r.json()
    return s, {"X-Write-Key": s["write_key"]}


def test_consent_required(client):
    r = client.post("/api/sessions", json={"consent": {"version": "v1", "items": {"read": True, "data": False}}})
    assert r.status_code == 400
    assert client.post("/api/sessions", json={"consent": {"version": "v1", "items": {}}}).status_code == 400


def test_random_ids_and_rotation_in_enrolment_order(client):
    ids, rots = set(), []
    for _ in range(7):
        s, _ = new_session(client)
        ids.add(s["pid"])
        rots.append(s["rotation"])
    assert len(ids) == 7 and all(p.startswith("P-") and len(p) == 12 for p in ids)
    assert rots == [0, 1, 2, 0, 1, 2, 0]


def test_write_key_required(client):
    s, h = new_session(client)
    demo = {"age": 25, "gender": "female", "licence_years": 6, "km_per_year": "5-15k",
            "adas_experience": "sometimes", "automated_driving_experience": "never"}
    assert client.put(f"/api/sessions/{s['pid']}/demographics", json=demo).status_code == 404
    assert client.put(f"/api/sessions/{s['pid']}/demographics", json=demo,
                      headers={"X-Write-Key": "wrong"}).status_code == 404
    assert client.put(f"/api/sessions/{s['pid']}/demographics", json=demo, headers=h).status_code == 200
    assert client.put(f"/api/sessions/{s['pid']}/demographics", json={**demo, "age": 12}, headers=h).status_code == 422


def test_questionnaire_ranges(client):
    s, h = new_session(client)
    url = f"/api/sessions/{s['pid']}/questionnaires"
    ok = {"kind": "sts_ad", "block": 1, "sat": 2, "clip": "scene-0103", "answers": {"i1": 7, "i2": 1}}
    assert client.post(url, json=ok, headers=h).status_code == 201
    assert client.post(url, json={**ok, "answers": {"i1": 8}}, headers=h).status_code == 400
    assert client.post(url, json={**ok, "clip": None}, headers=h).status_code == 400
    tlx = {"kind": "nasa_tlx", "block": 1, "sat": 2, "answers": {"mental": 100, "physical": 0}}
    assert client.post(url, json=tlx, headers=h).status_code == 201
    assert client.post(url, json={**tlx, "answers": {"mental": 101}}, headers=h).status_code == 400


def test_events_dedup_on_retry(client):
    s, h = new_session(client)
    url = f"/api/sessions/{s['pid']}/events"
    batch = {"events": [{"seq": 1, "type": "clip_start", "clip": "scene-0103"},
                        {"seq": 2, "type": "takeover", "frame": 40, "t_clip": 3.333}]}
    assert client.post(url, json=batch, headers=h).json() == {"stored": 2}
    assert client.post(url, json=batch, headers=h).json() == {"stored": 0}
    assert client.post(url, json={"events": [{"type": "x"}]}, headers=h).status_code == 400


def test_export_token_and_content(client):
    s, h = new_session(client)
    pid = s["pid"]
    client.put(f"/api/sessions/{pid}/demographics", headers=h, json={
        "age": 30, "gender": "male", "licence_years": 10, "km_per_year": ">15k",
        "adas_experience": "often", "automated_driving_experience": "never"})
    client.post(f"/api/sessions/{pid}/questionnaires", headers=h, json={
        "kind": "sts_ad", "block": 1, "sat": 1, "clip": "scene-0074", "answers": {"i1": 3}})
    client.post(f"/api/sessions/{pid}/events", headers=h, json={"events": [{"seq": 1, "type": "takeover", "frame": 50}]})
    client.post(f"/api/sessions/{pid}/complete", headers=h)

    assert client.get("/api/export").status_code == 401
    assert client.get("/api/export", headers={"Authorization": "Bearer nope"}).status_code == 401
    d = client.get("/api/export", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    sess = d["sessions"][0]
    assert sess["pid"] == pid and sess["consent"]["items"]["adult"] is True
    assert sess["demographics"]["age"] == 30 and sess["completed"]
    assert "write_key" not in sess
    assert d["questionnaires"][0]["answers"] == {"i1": 3}
    assert d["events"][0]["data"]["frame"] == 50
    # nothing that identifies a person or a machine is stored
    flat = str(d).lower()
    assert "testclient" not in flat and "127.0.0.1" not in flat and "user-agent" not in flat

    r = client.get("/api/export?format=csv&table=questionnaires", headers={"Authorization": f"Bearer {TOKEN}"})
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert rows[0]["answers.i1"] == "3" and rows[0]["clip"] == "scene-0074"


def test_export_disabled_without_token(tmp_path):
    c = TestClient(create_app(db_path=str(tmp_path / "s.db"), export_token=""))
    assert c.get("/api/export", headers={"Authorization": "Bearer "}).status_code == 403


def test_cors_restricted(client):
    pre = {"Access-Control-Request-Method": "POST"}
    ok = client.options("/api/sessions", headers={"Origin": "https://study.example", **pre})
    assert ok.headers.get("access-control-allow-origin") == "https://study.example"
    bad = client.options("/api/sessions", headers={"Origin": "https://evil.example", **pre})
    assert bad.headers.get("access-control-allow-origin") is None
