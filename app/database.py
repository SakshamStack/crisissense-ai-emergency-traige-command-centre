"""SQLite persistence and CRUD helpers for CrisisSense."""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.schemas import IncidentRecord, IncidentUpdateRequest, TriageExtraction

DEFAULT_DB_PATH = "crisissense.db"


def get_db_path(db_path: Optional[str | Path] = None) -> str:
    """Resolve the active SQLite database path."""
    if db_path is not None:
        return str(db_path)
    return os.getenv("CRISISSENSE_DB_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_connection(db_path: Optional[str | Path] = None) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection and ensure clean close."""
    resolved = get_db_path(db_path)
    conn = sqlite3.connect(resolved, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Optional[str | Path] = None) -> None:
    """Create the incidents table if it does not already exist."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                raw_message_masked TEXT NOT NULL,
                language TEXT NOT NULL,
                location TEXT,
                people_count INTEGER,
                injuries TEXT,
                resources_needed TEXT NOT NULL,
                urgency TEXT NOT NULL CHECK(urgency IN ('Critical', 'High', 'Medium', 'Low')),
                confidence REAL NOT NULL,
                reason TEXT NOT NULL,
                needs_human_verification INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending', 'Confirmed', 'Rejected')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_record(row: sqlite3.Row) -> IncidentRecord:
    resources = json.loads(row["resources_needed"]) if row["resources_needed"] else []
    return IncidentRecord(
        id=row["id"],
        raw_message_masked=row["raw_message_masked"],
        language=row["language"],
        location=row["location"],
        people_count=row["people_count"],
        injuries=row["injuries"],
        resources_needed=resources,
        urgency=row["urgency"],
        confidence=row["confidence"],
        reason=row["reason"],
        needs_human_verification=bool(row["needs_human_verification"]),
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def create_incident(
    raw_message_masked: str,
    extraction: TriageExtraction,
    db_path: Optional[str | Path] = None,
) -> IncidentRecord:
    """Insert a triaged incident into SQLite and return the stored record."""
    init_db(db_path)
    now = _utc_now_iso()
    needs_verification = int(
        extraction.needs_human_verification
        or extraction.confidence < 0.7
        or extraction.location is None
    )
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO incidents (
                raw_message_masked,
                language,
                location,
                people_count,
                injuries,
                resources_needed,
                urgency,
                confidence,
                reason,
                needs_human_verification,
                status,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
            """,
            (
                raw_message_masked,
                extraction.language,
                extraction.location,
                extraction.people_count,
                extraction.injuries,
                json.dumps(extraction.resources_needed),
                extraction.urgency,
                float(extraction.confidence),
                extraction.reason,
                needs_verification,
                now,
                now,
            ),
        )
        incident_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    return _row_to_record(row)


def list_incidents(db_path: Optional[str | Path] = None) -> list[IncidentRecord]:
    """Return all incidents sorted by urgency (Critical -> Low), then newest first."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM incidents
            ORDER BY
                CASE urgency
                    WHEN 'Critical' THEN 1
                    WHEN 'High' THEN 2
                    WHEN 'Medium' THEN 3
                    WHEN 'Low' THEN 4
                    ELSE 5
                END ASC,
                created_at DESC,
                id DESC
            """
        ).fetchall()
    return [_row_to_record(row) for row in rows]


def get_incident(
    incident_id: int, db_path: Optional[str | Path] = None
) -> Optional[IncidentRecord]:
    """Fetch a single incident by ID, or None if not found."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    return _row_to_record(row) if row is not None else None


def update_incident(
    incident_id: int,
    update: IncidentUpdateRequest,
    db_path: Optional[str | Path] = None,
) -> Optional[IncidentRecord]:
    """Apply an operator Confirm, Edit, or Reject action to an existing incident."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        existing = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if existing is None:
            return None

        now = _utc_now_iso()
        location = existing["location"]
        people_count = existing["people_count"]
        urgency = existing["urgency"]
        injuries = existing["injuries"]
        resources_needed = existing["resources_needed"]
        needs_human_verification = existing["needs_human_verification"]
        status = existing["status"]

        if update.action == "Confirm":
            status = "Confirmed"
            needs_human_verification = 0
        elif update.action == "Reject":
            status = "Rejected"
            needs_human_verification = 0
        elif update.action == "Edit":
            fields_set = update.model_fields_set
            if "location" in fields_set:
                location = update.location
            if "people_count" in fields_set:
                people_count = update.people_count
            if "urgency" in fields_set and update.urgency is not None:
                urgency = update.urgency
            if "injuries" in fields_set:
                injuries = update.injuries
            if "resources_needed" in fields_set and update.resources_needed is not None:
                resources_needed = json.dumps(update.resources_needed)

            if location is None:
                needs_human_verification = 1

        conn.execute(
            """
            UPDATE incidents
            SET location = ?,
                people_count = ?,
                urgency = ?,
                injuries = ?,
                resources_needed = ?,
                needs_human_verification = ?,
                status = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                location,
                people_count,
                urgency,
                injuries,
                resources_needed,
                needs_human_verification,
                status,
                now,
                incident_id,
            ),
        )
        updated_row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    return _row_to_record(updated_row)
