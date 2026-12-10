"""Study backend: participant sessions, questionnaires and the interaction log.

FastAPI + SQLite, one file. The React study app (hmi/src/study/) talks to it under
``/api``. Privacy by design:

* a session is created only after consent, with a random participant ID
  (``P-`` + 10 hex characters) and a separate random write key; no name, no e-mail;
* no IP address or user agent is stored, and the app never reads ``request.client``.
  Run uvicorn with ``--no-access-log`` (the Dockerfile does) so IPs are not logged
  either, and do not put a proxy in front that logs them;
* the export is protected by a token from the ``STUDY_EXPORT_TOKEN`` env variable;
  without the variable the export is disabled.

Environment:

  STUDY_DB               SQLite file (default ./study.sqlite3)
  STUDY_EXPORT_TOKEN     bearer token for GET /api/export (no token = export off)
  STUDY_ALLOWED_ORIGINS  comma-separated CORS origins (default: none, same origin only)
  STUDY_ROTATIONS        number of counterbalancing rotations (default 3)

  uvicorn study_api:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log
"""
from __future__ import annotations

import csv
import hmac
import io
import json
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    n            INTEGER PRIMARY KEY AUTOINCREMENT,  -- enrolment order -> rotation
    pid          TEXT UNIQUE NOT NULL,
    write_key    TEXT NOT NULL,
    rotation     INTEGER NOT NULL,
    created      TEXT NOT NULL,
    consent      TEXT NOT NULL,          -- JSON: version, items agreed, time
    demographics TEXT,                   -- JSON
    completed    TEXT,
    app_version  TEXT
);
CREATE TABLE IF NOT EXISTS questionnaires (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    pid      TEXT NOT NULL REFERENCES sessions(pid),
    kind     TEXT NOT NULL,              -- sts_ad | nasa_tlx
    block    INTEGER,
    sat      INTEGER,
    clip     TEXT,
    answers  TEXT NOT NULL,              -- JSON {item_id: value}
    received TEXT NOT NULL,
    UNIQUE (pid, kind, block, clip)
);
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    pid      TEXT NOT NULL REFERENCES sessions(pid),
    seq      INTEGER NOT NULL,           -- client sequence number (dedup on retry)
    type     TEXT NOT NULL,
    data     TEXT NOT NULL,              -- the full client event as JSON
    received TEXT NOT NULL,
    UNIQUE (pid, seq)
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            yield c
            c.commit()
        finally:
            c.close()


# --- request models -----------------------------------------------------------------

class Consent(BaseModel):
    version: str = Field(max_length=40)
    items: dict[str, bool]


class NewSession(BaseModel):
    consent: Consent
    app_version: str | None = Field(default=None, max_length=40)


class Demographics(BaseModel):
    age: int = Field(ge=18, le=99)
    gender: str = Field(max_length=40)
    licence_years: int = Field(ge=0, le=80)
    km_per_year: str = Field(max_length=40)
    adas_experience: str = Field(max_length=40)
    automated_driving_experience: str = Field(max_length=40)


class Questionnaire(BaseModel):
    kind: Literal["sts_ad", "nasa_tlx"]
    block: int = Field(ge=0, le=10)
    sat: int = Field(ge=1, le=3)
    clip: str | None = Field(default=None, max_length=40)
    answers: dict[str, int]


class EventBatch(BaseModel):
    events: list[dict[str, Any]] = Field(max_length=5000)


# --- app ----------------------------------------------------------------------------

def create_app(db_path: str | None = None, export_token: str | None = None,
               allowed_origins: list[str] | None = None, rotations: int | None = None) -> FastAPI:
    db_path = db_path or os.environ.get("STUDY_DB", "study.sqlite3")
    export_token = export_token if export_token is not None else os.environ.get("STUDY_EXPORT_TOKEN", "")
    if allowed_origins is None:
        allowed_origins = [o.strip() for o in os.environ.get("STUDY_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    rotations = rotations or int(os.environ.get("STUDY_ROTATIONS", "3"))
    store = Store(db_path)

    app = FastAPI(title="AV HMI study API", docs_url=None, redoc_url=None, openapi_url=None)
    if allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_methods=["GET", "POST", "PUT"],
                           allow_headers=["Content-Type", "X-Write-Key", "Authorization"])

    def session_row(pid: str, x_write_key: str = Header(default="")) -> sqlite3.Row:
        with store.conn() as c:
            row = c.execute("SELECT * FROM sessions WHERE pid = ?", (pid,)).fetchone()
        if row is None or not hmac.compare_digest(row["write_key"], x_write_key):
            raise HTTPException(404, "unknown session")
        return row

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.post("/api/sessions", status_code=201)
    def create_session(body: NewSession):
        if not body.consent.items or not all(body.consent.items.values()):
            raise HTTPException(400, "consent is required for every item")
        pid = "P-" + secrets.token_hex(5)
        key = secrets.token_urlsafe(24)
        consent = {"version": body.consent.version, "items": body.consent.items, "given": now()}
        with store.lock, store.conn() as c:
            n = c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            c.execute("INSERT INTO sessions (pid, write_key, rotation, created, consent, app_version) "
                      "VALUES (?, ?, ?, ?, ?, ?)",
                      (pid, key, n % rotations, now(), json.dumps(consent), body.app_version))
        return {"pid": pid, "write_key": key, "rotation": n % rotations}

    @app.put("/api/sessions/{pid}/demographics")
    def put_demographics(body: Demographics, row=Depends(session_row)):
        with store.conn() as c:
            c.execute("UPDATE sessions SET demographics = ? WHERE pid = ?", (body.model_dump_json(), row["pid"]))
        return {"ok": True}

    @app.post("/api/sessions/{pid}/questionnaires", status_code=201)
    def post_questionnaire(body: Questionnaire, row=Depends(session_row)):
        lo, hi = (1, 7) if body.kind == "sts_ad" else (0, 100)
        if not body.answers or any(not lo <= v <= hi for v in body.answers.values()):
            raise HTTPException(400, f"answers must be in {lo}..{hi}")
        if body.kind == "sts_ad" and not body.clip:
            raise HTTPException(400, "sts_ad needs a clip")
        with store.conn() as c:
            c.execute("INSERT OR REPLACE INTO questionnaires (pid, kind, block, sat, clip, answers, received) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (row["pid"], body.kind, body.block, body.sat, body.clip or "", json.dumps(body.answers), now()))
        return {"ok": True}

    @app.post("/api/sessions/{pid}/events", status_code=201)
    def post_events(body: EventBatch, row=Depends(session_row)):
        stored = 0
        with store.conn() as c:
            for e in body.events:
                if not isinstance(e.get("seq"), int) or not isinstance(e.get("type"), str):
                    raise HTTPException(400, "every event needs an integer seq and a type")
                cur = c.execute("INSERT OR IGNORE INTO events (pid, seq, type, data, received) VALUES (?, ?, ?, ?, ?)",
                                (row["pid"], e["seq"], e["type"][:40], json.dumps(e), now()))
                stored += cur.rowcount
        return {"stored": stored}

    @app.post("/api/sessions/{pid}/complete")
    def complete(row=Depends(session_row)):
        with store.conn() as c:
            c.execute("UPDATE sessions SET completed = ? WHERE pid = ?", (now(), row["pid"]))
        return {"ok": True}

    # --- export -----------------------------------------------------------------
    def require_token(authorization: str = Header(default="")):
        if not export_token:
            raise HTTPException(403, "export disabled: set STUDY_EXPORT_TOKEN")
        if not hmac.compare_digest(authorization, f"Bearer {export_token}"):
            raise HTTPException(401, "bad token")

    def dump() -> dict:
        with store.conn() as c:
            sessions = [dict(r) for r in c.execute(
                "SELECT n, pid, rotation, created, consent, demographics, completed, app_version FROM sessions ORDER BY n")]
            qs = [dict(r) for r in c.execute("SELECT * FROM questionnaires ORDER BY pid, id")]
            evs = [dict(r) for r in c.execute("SELECT * FROM events ORDER BY pid, seq")]
        for s in sessions:
            s["consent"] = json.loads(s["consent"])
            s["demographics"] = json.loads(s["demographics"]) if s["demographics"] else None
        for q in qs:
            q["answers"] = json.loads(q["answers"])
        for e in evs:
            e["data"] = json.loads(e["data"])
        return {"exported": now(), "sessions": sessions, "questionnaires": qs, "events": evs}

    @app.get("/api/export", dependencies=[Depends(require_token)])
    def export(format: Literal["json", "csv"] = "json",
               table: Literal["sessions", "questionnaires", "events"] = Query(default="sessions")):
        d = dump()
        if format == "json":
            return JSONResponse(d)
        rows = d[table]
        flat = []
        for r in rows:
            f = {}
            for k, v in r.items():
                if isinstance(v, dict):
                    for k2, v2 in v.items():
                        f[f"{k}.{k2}"] = json.dumps(v2) if isinstance(v2, (dict, list)) else v2
                else:
                    f[k] = v
            flat.append(f)
        cols: list[str] = []
        for f in flat:
            cols += [k for k in f if k not in cols]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols)
        w.writeheader()
        w.writerows(flat)
        return PlainTextResponse(buf.getvalue(), media_type="text/csv")

    return app

