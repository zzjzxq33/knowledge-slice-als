"""SQLite 存储：课程 + 转写任务。每次操作使用独立连接，线程安全。"""
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_COURSE_NAME = "未分类课程"
ACTIVE_STATUSES = ("pending", "extracting", "transcribing")

_COURSE_SELECT = """
SELECT
    c.id, c.name, c.description, c.created_at, c.updated_at,
    COUNT(j.id) AS video_count,
    COALESCE(SUM(CASE WHEN j.status = 'completed' THEN 1 ELSE 0 END), 0) AS completed_count,
    COALESCE(SUM(CASE WHEN j.status IN ('pending','extracting','transcribing') THEN 1 ELSE 0 END), 0) AS active_count,
    COALESCE(SUM(CASE WHEN j.status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count,
    COALESCE(SUM(j.duration), 0) AS total_duration,
    COALESCE(MAX(j.updated_at), c.updated_at) AS last_activity
FROM courses c
LEFT JOIN jobs j ON j.course_id = c.id
"""


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class JobStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _write(self, sql: str, params: tuple = ()) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:  # 事务提交
                    conn.execute(sql, params)
            finally:
                conn.close()

    def _read(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, params).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def _init(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS courses (
                            id          TEXT PRIMARY KEY,
                            name        TEXT NOT NULL,
                            description TEXT NOT NULL DEFAULT '',
                            created_at  TEXT NOT NULL,
                            updated_at  TEXT NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS jobs (
                            id             TEXT PRIMARY KEY,
                            course_id      TEXT,
                            original_name  TEXT NOT NULL,
                            provider       TEXT NOT NULL,
                            options        TEXT NOT NULL DEFAULT '{}',
                            status         TEXT NOT NULL DEFAULT 'pending',
                            progress       REAL NOT NULL DEFAULT 0,
                            message        TEXT NOT NULL DEFAULT '',
                            error          TEXT,
                            duration       REAL,
                            video_filename TEXT,
                            audio_filename TEXT,
                            result         TEXT,
                            created_at     TEXT NOT NULL,
                            updated_at     TEXT NOT NULL
                        )
                        """
                    )
                    columns = {
                        row["name"]
                        for row in conn.execute("PRAGMA table_info(jobs)").fetchall()
                    }
                    if "course_id" not in columns:
                        conn.execute("ALTER TABLE jobs ADD COLUMN course_id TEXT")
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_jobs_course_id ON jobs(course_id)"
                    )
                    self._migrate_orphan_jobs(conn)
            finally:
                conn.close()

    @staticmethod
    def _migrate_orphan_jobs(conn: sqlite3.Connection) -> None:
        """旧版本没有课程概念，把未归属任务统一放进「未分类课程」。"""
        orphan_count = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE course_id IS NULL OR course_id = ''"
        ).fetchone()[0]
        if not orphan_count:
            return
        row = conn.execute(
            "SELECT id FROM courses WHERE name = ? ORDER BY created_at LIMIT 1",
            (DEFAULT_COURSE_NAME,),
        ).fetchone()
        if row:
            course_id = row["id"]
        else:
            course_id = uuid.uuid4().hex
            now = utcnow_iso()
            conn.execute(
                "INSERT INTO courses (id, name, description, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (course_id, DEFAULT_COURSE_NAME, "已有视频自动归档于此，可重命名。", now, now),
            )
        conn.execute(
            "UPDATE jobs SET course_id = ? WHERE course_id IS NULL OR course_id = ''",
            (course_id,),
        )

    # ---- 课程 ----

    def create_course(self, name: str, description: str = "") -> dict:
        course_id = uuid.uuid4().hex
        now = utcnow_iso()
        self._write(
            "INSERT INTO courses (id, name, description, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (course_id, name, description, now, now),
        )
        return self.get_course(course_id)

    def get_course(self, course_id: str) -> dict | None:
        rows = self._read("SELECT * FROM courses WHERE id = ?", (course_id,))
        return rows[0] if rows else None

    def get_course_with_stats(self, course_id: str) -> dict | None:
        rows = self._read(_COURSE_SELECT + " WHERE c.id = ? GROUP BY c.id", (course_id,))
        return rows[0] if rows else None

    def list_courses(self) -> list[dict]:
        return self._read(_COURSE_SELECT + " GROUP BY c.id ORDER BY last_activity DESC")

    def update_course(self, course_id: str, **fields) -> None:
        if not fields:
            return
        fields["updated_at"] = utcnow_iso()
        keys = ", ".join(f"{k} = ?" for k in fields)
        self._write(f"UPDATE courses SET {keys} WHERE id = ?", (*fields.values(), course_id))

    def delete_course(self, course_id: str) -> None:
        self._write("DELETE FROM courses WHERE id = ?", (course_id,))

    def course_job_ids(self, course_id: str) -> list[str]:
        rows = self._read(
            "SELECT id FROM jobs WHERE course_id = ? ORDER BY created_at", (course_id,)
        )
        return [r["id"] for r in rows]

    def course_active_count(self, course_id: str) -> int:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        rows = self._read(
            f"SELECT COUNT(*) AS n FROM jobs WHERE course_id = ? AND status IN ({placeholders})",
            (course_id, *ACTIVE_STATUSES),
        )
        return rows[0]["n"] if rows else 0

    # ---- 转写任务 ----

    def create(self, id: str, course_id: str, original_name: str, provider: str,
               options: str, video_filename: str, audio_filename: str,
               duration=None) -> dict:
        now = utcnow_iso()
        self._write(
            "INSERT INTO jobs (id, course_id, original_name, provider, options, status, "
            "video_filename, audio_filename, duration, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)",
            (id, course_id, original_name, provider, options, video_filename,
             audio_filename, duration, now, now),
        )
        return self.get(id)

    def update(self, job_id: str, **fields) -> None:
        if not fields:
            return
        fields["updated_at"] = utcnow_iso()
        keys = ", ".join(f"{k} = ?" for k in fields)
        self._write(f"UPDATE jobs SET {keys} WHERE id = ?", (*fields.values(), job_id))

    def get(self, job_id: str) -> dict | None:
        rows = self._read(
            "SELECT j.*, c.name AS course_name FROM jobs j "
            "LEFT JOIN courses c ON c.id = j.course_id WHERE j.id = ?",
            (job_id,),
        )
        return rows[0] if rows else None

    def list(self, limit: int = 50, offset: int = 0, course_id: str | None = None) -> list[dict]:
        base = (
            "SELECT j.*, c.name AS course_name FROM jobs j "
            "LEFT JOIN courses c ON c.id = j.course_id "
        )
        if course_id:
            return self._read(
                base + "WHERE j.course_id = ? ORDER BY j.created_at DESC LIMIT ? OFFSET ?",
                (course_id, limit, offset),
            )
        return self._read(
            base + "ORDER BY j.created_at DESC LIMIT ? OFFSET ?", (limit, offset)
        )

    def delete(self, job_id: str) -> None:
        self._write("DELETE FROM jobs WHERE id = ?", (job_id,))
