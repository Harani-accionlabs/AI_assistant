"""SQLite storage. Every query is filtered by user_id, so users never see each other's leave.

SQLite is fine for a pilot. To move to PostgreSQL later, only this file changes.
"""
import contextlib
import datetime
import json
import pathlib
import sqlite3
import uuid

# Which status changes are allowed. Anything else is refused.
TRANSITIONS = {
    "applied": {"approved", "rejected", "cancelled"},
    "approved": {"cancelled"},
}


class Store:
    def __init__(self, path):
        self.path = str(path)
        pathlib.Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as con:
            con.execute("CREATE TABLE IF NOT EXISTS users ("
                        "user_id TEXT PRIMARY KEY, name TEXT, join_date TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS leaves ("
                        "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, leave_type TEXT NOT NULL, "
                        "start_date TEXT NOT NULL, end_date TEXT NOT NULL, days_by_year TEXT NOT NULL, "
                        "reason TEXT, status TEXT NOT NULL, source TEXT, created_at TEXT NOT NULL, "
                        "updated_at TEXT NOT NULL)")
            con.execute("CREATE INDEX IF NOT EXISTS leaves_user ON leaves (user_id, start_date)")

    @contextlib.contextmanager
    def _conn(self):
        """Open a connection, save changes if all went well (undo them if not), and ALWAYS close it.
        A connection left open blocks file deletion on Windows and leaks on a long-running server."""
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    # ---- users
    def get_join_date(self, user_id):
        with self._conn() as con:
            row = con.execute("SELECT join_date FROM users WHERE user_id=?", (user_id,)).fetchone()
        return datetime.date.fromisoformat(row["join_date"]) if row and row["join_date"] else None

    def set_user(self, user_id, name=None, join_date=None):
        with self._conn() as con:
            con.execute("INSERT INTO users (user_id, name, join_date) VALUES (?, ?, ?) "
                        "ON CONFLICT(user_id) DO UPDATE SET "
                        "name=COALESCE(excluded.name, name), join_date=COALESCE(excluded.join_date, join_date)",
                        (user_id, name, join_date.isoformat() if join_date else None))

    # ---- leaves
    @staticmethod
    def _row(row):
        d = dict(row)
        d["days_by_year"] = json.loads(d["days_by_year"])
        return d

    def add_leave(self, user_id, leave_type, start, end, days_by_year, reason="",
                  status="applied", source="user"):
        leave_id = uuid.uuid4().hex[:8]
        now = datetime.datetime.now().isoformat(timespec="seconds")
        with self._conn() as con:
            con.execute("INSERT INTO leaves (id, user_id, leave_type, start_date, end_date, days_by_year, "
                        "reason, status, source, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (leave_id, user_id, leave_type, start.isoformat(), end.isoformat(),
                         json.dumps(days_by_year), reason, status, source, now, now))
        return leave_id

    def list_leaves(self, user_id, statuses=None):
        sql, params = "SELECT * FROM leaves WHERE user_id=?", [user_id]
        if statuses:
            sql += " AND status IN (%s)" % ",".join("?" * len(statuses))
            params += list(statuses)
        with self._conn() as con:
            rows = con.execute(sql + " ORDER BY start_date", params).fetchall()
        return [self._row(r) for r in rows]

    def get_leave(self, user_id, leave_id):
        with self._conn() as con:
            row = con.execute("SELECT * FROM leaves WHERE id=? AND user_id=?", (leave_id, user_id)).fetchone()
        return self._row(row) if row else None

    def set_status(self, user_id, leave_id, new_status):
        """Returns (ok, message). Refuses leaves that belong to someone else or illegal changes."""
        leave = self.get_leave(user_id, leave_id)
        if leave is None:
            return False, f"No leave with number {leave_id} was found for you."
        if new_status not in TRANSITIONS.get(leave["status"], set()):
            return False, f"A leave that is '{leave['status']}' cannot be changed to '{new_status}'."
        with self._conn() as con:
            con.execute("UPDATE leaves SET status=?, updated_at=? WHERE id=? AND user_id=?",
                        (new_status, datetime.datetime.now().isoformat(timespec="seconds"), leave_id, user_id))
        return True, "ok"
