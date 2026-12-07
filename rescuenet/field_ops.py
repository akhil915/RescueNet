"""Persistent, local-first incident and responder tracking for RescueNet.

Incident records and their simulator-message links are persisted here; delivery
state itself belongs to the in-memory network simulator. Nothing dispatches
emergency services or claims to verify reports.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
import uuid


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("RESCUENET_FIELD_DB") or BASE_DIR / "instance" / "field_ops.sqlite3")
INCIDENT_CATEGORIES = {
    "medical", "trapped person", "rescue request", "fire", "flood",
    "infrastructure", "food and water", "shelter", "other",
}
INCIDENT_STATUSES = {"reported", "triaged", "assigned", "on_scene", "resolved", "duplicate", "closed"}
RESOURCE_STATUSES = {"available", "off_duty"}
ACTIVE_STATUSES = {"reported", "triaged", "assigned", "on_scene"}
STATUS_TRANSITIONS = {
    "reported": {"reported", "triaged", "assigned", "resolved", "duplicate"},
    "triaged": {"reported", "triaged", "assigned", "resolved", "duplicate"},
    "assigned": {"triaged", "assigned", "on_scene", "resolved"},
    "on_scene": {"assigned", "on_scene", "resolved"},
    "resolved": {"resolved", "triaged", "closed"},
    "duplicate": {"duplicate", "triaged", "closed"},
    "closed": {"closed", "triaged"},
}


class FieldOpsError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(DB_PATH), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 10000")
    return db


def _purge_phone_share_data(db: sqlite3.Connection) -> None:
    now_dt = datetime.now(timezone.utc)
    now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata_cutoff = (now_dt - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.execute("""
        DELETE FROM phone_locations WHERE session_id IN (
          SELECT id FROM phone_share_sessions WHERE revoked_at IS NOT NULL OR expires_at <= ?
        )
    """, (now,))
    db.execute("""
        DELETE FROM phone_share_sessions
        WHERE expires_at <= ? OR revoked_at <= ?
    """, (metadata_cutoff, metadata_cutoff))


def init_db() -> None:
    with connect() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS responders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                callsign TEXT NOT NULL COLLATE NOCASE UNIQUE,
                team TEXT NOT NULL DEFAULT '',
                capabilities TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'available'
                    CHECK(status IN ('available', 'off_duty')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                priority INTEGER NOT NULL CHECK(priority BETWEEN 1 AND 4),
                description TEXT NOT NULL,
                location_text TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                location_source TEXT NOT NULL DEFAULT 'reported'
                    CHECK(location_source IN ('reported', 'gps', 'map')),
                people_affected INTEGER NOT NULL DEFAULT 1 CHECK(people_affected >= 0),
                hazards TEXT NOT NULL DEFAULT '',
                reported_by TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'reported',
                assigned_resource_id INTEGER REFERENCES responders(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS incident_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                details TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS mesh_dispatches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
                message_id TEXT NOT NULL,
                source_node INTEGER NOT NULL,
                destination_node INTEGER NOT NULL,
                category TEXT NOT NULL,
                created_at TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS responder_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                responder_id INTEGER NOT NULL REFERENCES responders(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                details TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS phone_share_sessions (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                label TEXT NOT NULL DEFAULT 'Participant',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consented_at TEXT,
                consent_version TEXT,
                message_consent_at TEXT,
                mobility_status TEXT NOT NULL DEFAULT 'unknown',
                revoked_at TEXT
            );
            CREATE TABLE IF NOT EXISTS phone_locations (
                session_id TEXT PRIMARY KEY REFERENCES phone_share_sessions(id) ON DELETE CASCADE,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                accuracy REAL NOT NULL,
                recorded_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_incidents_priority_time
                ON incidents(priority, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_incidents_status
                ON incidents(status);
            CREATE INDEX IF NOT EXISTS idx_events_incident_time
                ON incident_events(incident_id, created_at DESC, id DESC);
            CREATE INDEX IF NOT EXISTS idx_phone_share_expiry
                ON phone_share_sessions(expires_at, revoked_at);
        """)
        _purge_phone_share_data(db)
        share_columns = {row["name"] for row in db.execute("PRAGMA table_info(phone_share_sessions)").fetchall()}
        if "consent_version" not in share_columns:
            db.execute("ALTER TABLE phone_share_sessions ADD COLUMN consent_version TEXT")
        if "message_consent_at" not in share_columns:
            db.execute("ALTER TABLE phone_share_sessions ADD COLUMN message_consent_at TEXT")
        if "mobility_status" not in share_columns:
            db.execute("ALTER TABLE phone_share_sessions ADD COLUMN mobility_status TEXT NOT NULL DEFAULT 'unknown'")


def _row_dict(row):
    return dict(row) if row is not None else None


def list_incidents(status: str = "open", category: str = "", priority: int | None = None,
                   query: str = "", limit: int = 500) -> list[dict]:
    clauses, values = [], []
    if status == "open":
        clauses.append("i.status IN ('reported','triaged','assigned','on_scene')")
    elif status and status != "all":
        if status not in INCIDENT_STATUSES:
            raise FieldOpsError("Unknown incident status")
        clauses.append("i.status = ?")
        values.append(status)
    if category:
        if category not in INCIDENT_CATEGORIES:
            raise FieldOpsError("Unknown incident category")
        clauses.append("i.category = ?")
        values.append(category)
    if priority is not None:
        clauses.append("i.priority = ?")
        values.append(priority)
    if query:
        clauses.append("(i.id LIKE ? OR i.description LIKE ? OR i.location_text LIKE ? OR i.reported_by LIKE ? OR i.hazards LIKE ?)")
        values.extend([f"%{query}%"] * 5)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(1, min(int(limit), 100000)))
    with connect() as db:
        rows = db.execute(f"""
            SELECT i.*, r.callsign AS assigned_callsign, r.team AS assigned_team
            FROM incidents i LEFT JOIN responders r ON r.id = i.assigned_resource_id
            {where}
            ORDER BY CASE WHEN i.status IN ('resolved','duplicate','closed') THEN 1 ELSE 0 END,
                     i.priority ASC, i.created_at DESC
            LIMIT ?
        """, values).fetchall()
        return [_row_dict(row) for row in rows]


def get_incident(incident_id: str) -> dict | None:
    with connect() as db:
        row = db.execute("""
            SELECT i.*, r.callsign AS assigned_callsign, r.team AS assigned_team
            FROM incidents i LEFT JOIN responders r ON r.id = i.assigned_resource_id
            WHERE i.id = ?
        """, (incident_id,)).fetchone()
        if row is None:
            return None
        result = _row_dict(row)
        result["events"] = [
            _row_dict(event) for event in db.execute(
                "SELECT * FROM incident_events WHERE incident_id = ? ORDER BY created_at DESC, id DESC",
                (incident_id,),
            ).fetchall()
        ]
        result["mesh_dispatches"] = [
            _row_dict(dispatch) for dispatch in db.execute(
                "SELECT * FROM mesh_dispatches WHERE incident_id = ? ORDER BY created_at DESC, id DESC",
                (incident_id,),
            ).fetchall()
        ]
        return result


def _event(db, incident_id: str, event_type: str, details: str, actor: str = "") -> None:
    db.execute(
        "INSERT INTO incident_events (incident_id,event_type,details,actor,created_at) VALUES (?,?,?,?,?)",
        (incident_id, event_type, details, actor[:80], utc_now()),
    )


def record_mesh_dispatch(incident_id: str, message_id: str, source_node: int,
                         destination_node: int, category: str, actor: str = "") -> dict:
    """Link a simulated network transmission to a reviewed field incident."""
    if not message_id or len(message_id) > 80:
        raise FieldOpsError("Invalid simulator message ID")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        incident = db.execute("SELECT status FROM incidents WHERE id=?", (incident_id,)).fetchone()
        if incident is None:
            raise FieldOpsError("Incident not found", 404)
        if incident["status"] not in {"triaged", "assigned", "on_scene"}:
            raise FieldOpsError("Review and triage the incident before sending it through the simulated mesh", 409)
        now = utc_now()
        cursor = db.execute("""
            INSERT INTO mesh_dispatches
                (incident_id,message_id,source_node,destination_node,category,created_at,actor)
            VALUES (?,?,?,?,?,?,?)
        """, (incident_id, message_id, source_node, destination_node, category, now, actor[:80]))
        _event(db, incident_id, "mesh_dispatch",
               f"Sent incident summary through the simulated mesh as {message_id} (node {source_node} to node {destination_node}; {category}).",
               actor)
        row = db.execute("SELECT * FROM mesh_dispatches WHERE id=?", (cursor.lastrowid,)).fetchone()
        return _row_dict(row)


def create_incident(data: dict) -> dict:
    category = str(data.get("category", "")).strip().lower()
    if category not in INCIDENT_CATEGORIES:
        raise FieldOpsError("Choose a valid incident category")
    try:
        priority = int(data.get("priority", 2))
    except (TypeError, ValueError):
        raise FieldOpsError("Priority must be between 1 and 4") from None
    if priority not in range(1, 5):
        raise FieldOpsError("Priority must be between 1 and 4")
    description = str(data.get("description", "")).strip()
    location_text = str(data.get("location_text", "")).strip()
    if not description or len(description) > 1200:
        raise FieldOpsError("Describe the incident in 1–1,200 characters")
    if not location_text or len(location_text) > 240:
        raise FieldOpsError("Enter a landmark, address, or location description (max 240 characters)")
    raw_lat, raw_lon = data.get("latitude"), data.get("longitude")
    if (raw_lat in (None, "")) != (raw_lon in (None, "")):
        raise FieldOpsError("Enter both latitude and longitude, or leave both blank")
    latitude = longitude = None
    if raw_lat not in (None, ""):
        try:
            latitude, longitude = float(raw_lat), float(raw_lon)
        except (TypeError, ValueError):
            raise FieldOpsError("Coordinates must be numbers") from None
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise FieldOpsError("Coordinates are outside valid latitude/longitude ranges")
    try:
        people = int(data.get("people_affected", 1))
    except (TypeError, ValueError):
        raise FieldOpsError("People affected must be a whole number") from None
    if people < 0 or people > 100000:
        raise FieldOpsError("People affected must be between 0 and 100,000")
    hazards = str(data.get("hazards", "")).strip()
    reporter = str(data.get("reported_by", "")).strip()
    if len(hazards) > 500 or len(reporter) > 80:
        raise FieldOpsError("Hazards or reporter field is too long")
    source = str(data.get("location_source", "reported")).strip().lower()
    if source not in {"reported", "gps", "map"}:
        source = "reported"
    now = utc_now()
    incident_id = f"RN-{datetime.now(timezone.utc):%y%m%d}-{uuid.uuid4().hex[:6].upper()}"
    with connect() as db:
        db.execute("""
            INSERT INTO incidents
              (id,category,priority,description,location_text,latitude,longitude,location_source,
               people_affected,hazards,reported_by,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,'reported',?,?)
        """, (incident_id, category, priority, description, location_text, latitude, longitude,
              source, people, hazards, reporter, now, now))
        _event(db, incident_id, "reported", "Report received; not independently verified.", reporter)
    return get_incident(incident_id)


def update_incident(incident_id: str, data: dict) -> dict | None:
    actor = str(data.get("actor", "")).strip()[:80]
    note = str(data.get("note", "")).strip()
    if len(note) > 1200:
        raise FieldOpsError("Update note must be 1,200 characters or fewer")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if current is None:
            return None
        old = _row_dict(current)
        status = str(data.get("status", old["status"])).strip().lower()
        if status not in STATUS_TRANSITIONS[old["status"]]:
            raise FieldOpsError(f"Cannot move an incident from {old['status']} to {status}")
        try:
            priority = int(data.get("priority", old["priority"]))
        except (TypeError, ValueError):
            raise FieldOpsError("Priority must be between 1 and 4") from None
        if priority not in range(1, 5):
            raise FieldOpsError("Priority must be between 1 and 4")
        resource_value = data.get("resource_id", old["assigned_resource_id"])
        try:
            resource_id = None if resource_value in (None, "", 0, "0") else int(resource_value)
        except (TypeError, ValueError):
            raise FieldOpsError("Select a valid responder unit") from None
        if resource_id is not None:
            resource = db.execute("SELECT * FROM responders WHERE id = ?", (resource_id,)).fetchone()
            if resource is None:
                raise FieldOpsError("Responder unit not found")
            if resource["status"] != "available":
                raise FieldOpsError("That responder unit is off duty")
            already_assigned = db.execute("""
                SELECT id FROM incidents WHERE assigned_resource_id = ?
                AND status IN ('assigned','on_scene') AND id != ? LIMIT 1
            """, (resource_id, incident_id)).fetchone()
            if already_assigned:
                raise FieldOpsError("That responder unit is already assigned to another active incident", 409)
        if status in {"resolved", "duplicate", "closed"}:
            resource_id = None
        elif resource_id is not None and status in {"reported", "triaged"}:
            status = "assigned"
        elif status in {"reported", "triaged"}:
            resource_id = None
        if status in {"assigned", "on_scene"} and resource_id is None:
            raise FieldOpsError("Select an available responder unit before setting this status")
        now = utc_now()
        db.execute("""
            UPDATE incidents SET status=?, priority=?, assigned_resource_id=?, updated_at=? WHERE id=?
        """, (status, priority, resource_id, now, incident_id))
        if status != old["status"]:
            _event(db, incident_id, "status", f"Status changed from {old['status']} to {status}.", actor)
        if priority != old["priority"]:
            _event(db, incident_id, "priority", f"Priority changed from P{old['priority']} to P{priority}.", actor)
        if resource_id != old["assigned_resource_id"]:
            resource_name = None
            if resource_id is not None:
                resource_row = db.execute("SELECT callsign FROM responders WHERE id=?", (resource_id,)).fetchone()
                resource_name = resource_row["callsign"] if resource_row else None
            _event(db, incident_id, "assignment", f"Responder assignment: {resource_name or 'unassigned'}.", actor)
        if note:
            _event(db, incident_id, "update", note, actor)
    return get_incident(incident_id)


def list_responders() -> list[dict]:
    with connect() as db:
        rows = db.execute("""
            SELECT r.*,
              (SELECT i.id FROM incidents i WHERE i.assigned_resource_id=r.id
                AND i.status IN ('assigned','on_scene') LIMIT 1) AS active_incident_id
            FROM responders r ORDER BY r.status, r.callsign COLLATE NOCASE
        """).fetchall()
        result = [_row_dict(row) for row in rows]
        for item in result:
            item["availability"] = "assigned" if item["active_incident_id"] else item["status"]
        return result


def create_responder(data: dict) -> dict:
    callsign = str(data.get("callsign", "")).strip()
    team = str(data.get("team", "")).strip()
    capabilities = str(data.get("capabilities", "")).strip()
    actor = str(data.get("actor", "")).strip()[:80]
    if not callsign or len(callsign) > 60:
        raise FieldOpsError("Enter a callsign or unit name (max 60 characters)")
    if len(team) > 100 or len(capabilities) > 240:
        raise FieldOpsError("Team or capability field is too long")
    with connect() as db:
        try:
            cursor = db.execute(
                "INSERT INTO responders (callsign,team,capabilities,created_at) VALUES (?,?,?,?)",
                (callsign, team, capabilities, utc_now()),
            )
        except sqlite3.IntegrityError:
            raise FieldOpsError("That callsign or unit name already exists", 409) from None
        db.execute(
            "INSERT INTO responder_events (responder_id,event_type,details,actor,created_at) VALUES (?,?,?,?,?)",
            (cursor.lastrowid, "created", "Responder unit added to the local roster.", actor, utc_now()),
        )
        row = db.execute("SELECT * FROM responders WHERE id=?", (cursor.lastrowid,)).fetchone()
        return _row_dict(row)


def update_responder(resource_id: int, data: dict) -> dict | None:
    status = str(data.get("status", "")).strip().lower()
    actor = str(data.get("actor", "")).strip()[:80]
    if status not in RESOURCE_STATUSES:
        raise FieldOpsError("Responder status must be available or off duty")
    with connect() as db:
        row = db.execute("SELECT * FROM responders WHERE id=?", (resource_id,)).fetchone()
        if row is None:
            return None
        if status == "off_duty":
            assignment = db.execute("""
                SELECT id FROM incidents WHERE assigned_resource_id=?
                AND status IN ('assigned','on_scene') LIMIT 1
            """, (resource_id,)).fetchone()
            if assignment:
                raise FieldOpsError("This unit is assigned to an active incident; reassign it first", 409)
        db.execute("UPDATE responders SET status=? WHERE id=?", (status, resource_id))
        if status != row["status"]:
            db.execute(
                "INSERT INTO responder_events (responder_id,event_type,details,actor,created_at) VALUES (?,?,?,?,?)",
                (resource_id, "availability", f"Availability changed from {row['status']} to {status}.", actor, utc_now()),
            )
        return _row_dict(db.execute("SELECT * FROM responders WHERE id=?", (resource_id,)).fetchone())


def summary() -> dict:
    with connect() as db:
        counts = db.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status IN ('reported','triaged','assigned','on_scene') THEN 1 ELSE 0 END) AS open,
                   SUM(CASE WHEN priority=1 AND status IN ('reported','triaged','assigned','on_scene') THEN 1 ELSE 0 END) AS p1,
                   SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL
                         AND status IN ('reported','triaged','assigned','on_scene') THEN 1 ELSE 0 END) AS located
            FROM incidents
        """).fetchone()
        resources = db.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN r.status='available' AND NOT EXISTS (
                     SELECT 1 FROM incidents i WHERE i.assigned_resource_id=r.id
                     AND i.status IN ('assigned','on_scene')) THEN 1 ELSE 0 END) AS available
            FROM responders r
        """).fetchone()
        return {
            "incidents_total": counts["total"] or 0,
            "incidents_open": counts["open"] or 0,
            "p1_open": counts["p1"] or 0,
            "located_open": counts["located"] or 0,
            "responders_total": resources["total"] or 0,
            "responders_available": resources["available"] or 0,
        }


def export_incidents_csv_rows() -> tuple[list[str], list[list[object]]]:
    fields = ["Incident ID", "Reported UTC", "Updated UTC", "Category", "Priority", "Status",
              "Description", "Location", "Latitude", "Longitude", "Location source",
              "People affected", "Hazards", "Reported by", "Assigned unit"]
    incidents = list_incidents(status="all", limit=100000)
    rows = [[i["id"], i["created_at"], i["updated_at"], i["category"], f"P{i['priority']}", i["status"],
             i["description"], i["location_text"], i["latitude"], i["longitude"], i["location_source"],
             i["people_affected"], i["hazards"], i["reported_by"], i["assigned_callsign"] or ""] for i in incidents]
    return fields, rows


def export_activity_csv_rows() -> tuple[list[str], list[list[object]]]:
    fields = ["Date/time UTC", "Incident or unit", "Record type", "Event", "Activity", "Operator callsign"]
    with connect() as db:
        rows = db.execute("""
            SELECT e.created_at AS at, e.incident_id AS subject, 'incident' AS kind,
                   e.event_type AS event, e.details, e.actor
            FROM incident_events e
            UNION ALL
            SELECT e.created_at AS at, r.callsign AS subject, 'responder' AS kind,
                   e.event_type AS event, e.details, e.actor
            FROM responder_events e JOIN responders r ON r.id=e.responder_id
            ORDER BY at, subject
        """).fetchall()
    result = [[r["at"], r["subject"], r["kind"], r["event"], r["details"], r["actor"]] for r in rows]
    return fields, result


def _share_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_phone_share_session(hours: int = 4) -> dict:
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        raise FieldOpsError("Choose a sharing period from 1 to 12 hours") from None
    if not 1 <= hours <= 12:
        raise FieldOpsError("Choose a sharing period from 1 to 12 hours")
    token = secrets.token_urlsafe(32)
    session_id = uuid.uuid4().hex[:12].upper()
    now_dt = datetime.now(timezone.utc)
    created_at = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = (now_dt.replace(microsecond=0) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with connect() as db:
        db.execute("""
            INSERT INTO phone_share_sessions (id,token_hash,created_at,expires_at)
            VALUES (?,?,?,?)
        """, (session_id, _share_token_hash(token), created_at, expires_at))
    return {"id": session_id, "token": token, "created_at": created_at, "expires_at": expires_at}


def get_phone_share_session(token: str) -> dict | None:
    if not token or len(token) > 128:
        return None
    with connect() as db:
        row = db.execute("SELECT * FROM phone_share_sessions WHERE token_hash=?", (_share_token_hash(token),)).fetchone()
        if row is None:
            return None
        result = _row_dict(row)
        result["active"] = result["revoked_at"] is None and result["expires_at"] > utc_now()
        return result


def list_phone_share_sessions() -> list[dict]:
    now = utc_now()
    with connect() as db:
        # Keep only the latest coordinate per active consent. Clear it on stop or expiry.
        _purge_phone_share_data(db)
        rows = db.execute("""
            SELECT s.id,s.label,s.created_at,s.expires_at,s.consented_at,s.message_consent_at,s.mobility_status,s.revoked_at,
                   l.latitude,l.longitude,l.accuracy,l.recorded_at
            FROM phone_share_sessions s LEFT JOIN phone_locations l ON l.session_id=s.id
            ORDER BY s.created_at DESC LIMIT 100
        """).fetchall()
        result = [_row_dict(row) for row in rows]
    for item in result:
        item["active"] = item["revoked_at"] is None and item["expires_at"] > now
        item["sharing"] = item["active"] and item["consented_at"] is not None and item["recorded_at"] is not None
        item["messages_enabled"] = item["active"] and item["message_consent_at"] is not None
        item["stale"] = bool(item["sharing"] and (datetime.now(timezone.utc) - datetime.strptime(item["recorded_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() > 45)
    return result


def update_phone_location(token: str, data: dict) -> dict:
    if not token or len(token) > 128:
        raise FieldOpsError("This sharing link is invalid or expired", 404)
    action = str(data.get("action", "update")).strip().lower()
    if action not in {"start", "update", "stop"}:
        raise FieldOpsError("Unknown sharing action")
    token_hash = _share_token_hash(token)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute("SELECT * FROM phone_share_sessions WHERE token_hash=?", (token_hash,)).fetchone()
        if session is None:
            raise FieldOpsError("This sharing link is invalid or expired", 404)
        if session["revoked_at"] is not None:
            raise FieldOpsError("Location sharing has been stopped", 410)
        now = utc_now()
        if session["expires_at"] <= now:
            raise FieldOpsError("This sharing link has expired", 410)
        if action == "stop":
            db.execute("UPDATE phone_share_sessions SET revoked_at=?, mobility_status='unknown' WHERE id=?", (now, session["id"]))
            db.execute("DELETE FROM phone_locations WHERE session_id=?", (session["id"],))
            return {"status": "stopped"}
        if action == "start":
            if data.get("consent") is not True:
                raise FieldOpsError("Sharing requires the phone user’s explicit consent")
            label = str(data.get("label", "")).strip()
            if not label or len(label) > 60:
                raise FieldOpsError("Choose a short team callsign before sharing")
            db.execute("""
                UPDATE phone_share_sessions SET label=?,
                    consented_at=COALESCE(consented_at,?),
                    consent_version=COALESCE(consent_version,'location-share-v1')
                WHERE id=?
            """, (label, now, session["id"]))
        elif session["consented_at"] is None:
            raise FieldOpsError("Press Start sharing and accept the location notice first", 403)
        prior = db.execute("SELECT recorded_at FROM phone_locations WHERE session_id=?", (session["id"],)).fetchone()
        if action == "update" and prior:
            elapsed = (datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ") -
                       datetime.strptime(prior["recorded_at"], "%Y-%m-%dT%H:%M:%SZ")).total_seconds()
            if elapsed < 4:
                raise FieldOpsError("Location updates are limited to one every few seconds", 429)
        try:
            latitude, longitude = float(data.get("latitude")), float(data.get("longitude"))
            accuracy = float(data.get("accuracy"))
        except (TypeError, ValueError):
            raise FieldOpsError("Coordinates and accuracy must be numbers") from None
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise FieldOpsError("Coordinates are outside valid latitude/longitude ranges")
        if not (0 <= accuracy <= 50000):
            raise FieldOpsError("Location accuracy must be between 0 and 50,000 metres")
        db.execute("""
            INSERT INTO phone_locations (session_id,latitude,longitude,accuracy,recorded_at)
            VALUES (?,?,?,?,?)
            ON CONFLICT(session_id) DO UPDATE SET
              latitude=excluded.latitude, longitude=excluded.longitude,
              accuracy=excluded.accuracy, recorded_at=excluded.recorded_at
        """, (session["id"], latitude, longitude, accuracy, now))
    return {"status": "sharing", "recorded_at": now}


def update_phone_message_consent(token: str, enabled: bool) -> dict:
    if not token or len(token) > 128:
        raise FieldOpsError("This sharing link is invalid or expired", 404)
    now = utc_now()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute("SELECT * FROM phone_share_sessions WHERE token_hash=?", (_share_token_hash(token),)).fetchone()
        if session is None:
            raise FieldOpsError("This sharing link is invalid or expired", 404)
        if session["revoked_at"] is not None or session["expires_at"] <= now:
            raise FieldOpsError("This sharing link has expired or been stopped", 410)
        if session["consented_at"] is None:
            raise FieldOpsError("Start location sharing before enabling phone messages", 403)
        db.execute("UPDATE phone_share_sessions SET message_consent_at=? WHERE id=?", (now if enabled else None, session["id"]))
    return {"messages_enabled": bool(enabled)}


def update_phone_mobility_status(token: str, status: str) -> dict:
    allowed = {"unknown", "need_rescue", "can_evacuate", "safe"}
    status = str(status or "unknown").strip().lower()
    if status not in allowed:
        raise FieldOpsError("Choose a valid assistance status")
    if not token or len(token) > 128:
        raise FieldOpsError("This sharing link is invalid or expired", 404)
    now = utc_now()
    with connect() as db:
        session = db.execute("SELECT * FROM phone_share_sessions WHERE token_hash=?", (_share_token_hash(token),)).fetchone()
        if session is None:
            raise FieldOpsError("This sharing link is invalid or expired", 404)
        if session["revoked_at"] is not None or session["expires_at"] <= now:
            raise FieldOpsError("This phone-sharing link has expired or been stopped", 410)
        if session["consented_at"] is None:
            raise FieldOpsError("Start location sharing before updating your assistance status", 403)
        db.execute("UPDATE phone_share_sessions SET mobility_status=? WHERE id=?", (status, session["id"]))
    return {"mobility_status": status, "updated_at": now}


def revoke_phone_share_session(session_id: str) -> bool:
    now = utc_now()
    with connect() as db:
        cursor = db.execute("UPDATE phone_share_sessions SET revoked_at=?, mobility_status='unknown' WHERE id=? AND revoked_at IS NULL", (now, session_id))
        if cursor.rowcount:
            db.execute("DELETE FROM phone_locations WHERE session_id=?", (session_id,))
        return bool(cursor.rowcount)


init_db()


def _expire_phone_locations_loop() -> None:
    while True:
        time.sleep(60)
        try:
            with connect() as db:
                _purge_phone_share_data(db)
        except sqlite3.Error:
            # A later pass retries transient database locks.
            continue


threading.Thread(target=_expire_phone_locations_loop, name="rescuenet-location-expiry", daemon=True).start()
