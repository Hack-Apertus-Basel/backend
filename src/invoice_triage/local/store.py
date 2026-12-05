"""Human edits: recorded, pinned and kept apart from the scoring path.

A confirmed edit is LOCKED: a re-run of the pipeline must not overwrite it (`apply_locks`). Edits become
training or retrieval material only after a second, explicit approval (`approve`), and each edit keeps the
prompt version and model revision that produced the value the human corrected.
This file is its own SQLite database; it never touches elsinore.sqlite, and the Kaggle submission code
never imports this package (tests/local_test.py enforces that).
"""

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    field TEXT NOT NULL,
    model_value TEXT,
    human_value TEXT,
    evidence TEXT,
    reviewer TEXT NOT NULL,
    ts REAL NOT NULL,
    prompt_version TEXT,
    model_revision TEXT,
    status TEXT NOT NULL DEFAULT 'pending'   -- pending | approved | rejected (for training use only)
)
"""


def _get(d: dict, path: str):
    for key in path.split("."):
        d = d.get(key) if isinstance(d, dict) else None
    return d


def _set(d: dict, path: str, value) -> None:
    *head, last = path.split(".")
    for key in head:
        d = d.setdefault(key, {})
    d[last] = value


class CorrectionStore:
    def __init__(self, path: str | Path = "data/corrections.sqlite") -> None:
        self.con = sqlite3.connect(str(path), check_same_thread=False)
        self.con.execute(SCHEMA)
        self.con.commit()

    def record_edit(
        self,
        invoice_id: str,
        field: str,
        model_value,
        human_value,
        reviewer: str,
        evidence: dict | None = None,
        prompt_version: str | None = None,
        model_revision: str | None = None,
    ) -> int:
        """Store a human edit. The field is locked from this moment (latest edit wins)."""
        cur = self.con.execute(
            "INSERT INTO edits (invoice_id, field, model_value, human_value, evidence, reviewer, ts,"
            " prompt_version, model_revision) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                invoice_id,
                field,
                json.dumps(model_value),
                json.dumps(human_value),
                json.dumps(evidence or {}),
                reviewer,
                time.time(),
                prompt_version,
                model_revision,
            ),
        )
        self.con.commit()
        return int(cur.lastrowid)

    def locked_fields(self, invoice_id: str) -> dict:
        rows = self.con.execute(
            "SELECT field, human_value FROM edits WHERE invoice_id=? ORDER BY id", (invoice_id,)
        )
        return {
            field: json.loads(value) for field, value in rows
        }  # later edits overwrite earlier ones

    def apply_locks(self, invoice_id: str, extraction: dict) -> tuple[dict, list[str]]:
        """Pin every confirmed field into a copy of the extraction; returns it and the locked field paths."""
        out = json.loads(json.dumps(extraction))
        locked = self.locked_fields(invoice_id)
        for field, value in locked.items():
            _set(out, field, value)
        return out, sorted(locked)

    def set_status(self, edit_id: int, status: str) -> None:
        if status not in ("pending", "approved", "rejected"):
            raise ValueError(status)
        self.con.execute("UPDATE edits SET status=? WHERE id=?", (status, edit_id))
        self.con.commit()

    def training_candidates(self, exclude_invoices: set[str] = frozenset()) -> list[dict]:
        """Approved edits only, never from the held-out invoices (pass them in `exclude_invoices`)."""
        rows = self.con.execute(
            "SELECT invoice_id, field, model_value, human_value, prompt_version, model_revision"
            " FROM edits WHERE status='approved' ORDER BY id"
        ).fetchall()
        keys = (
            "invoice_id",
            "field",
            "model_value",
            "human_value",
            "prompt_version",
            "model_revision",
        )
        out = [dict(zip(keys, r)) for r in rows if r[0] not in exclude_invoices]
        for row in out:
            row["model_value"] = json.loads(row["model_value"])
            row["human_value"] = json.loads(row["human_value"])
        return out
