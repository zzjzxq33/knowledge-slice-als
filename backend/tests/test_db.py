"""数据库迁移测试：旧版本任务自动归入「未分类课程」。"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import DEFAULT_COURSE_NAME, JobStore  # noqa: E402

OLD_JOBS_SCHEMA = """
CREATE TABLE jobs (
    id             TEXT PRIMARY KEY,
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


class MigrationTest(unittest.TestCase):
    def test_legacy_jobs_get_default_course(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            conn = sqlite3.connect(db_path)
            conn.execute(OLD_JOBS_SCHEMA)
            conn.execute(
                "INSERT INTO jobs (id, original_name, provider, options, status, progress, "
                "message, duration, video_filename, audio_filename, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("legacy", "旧视频.mp4", "mock", "{}", "completed", 100,
                 "转写完成", 120.0, "source.mp4", "audio.wav",
                 "2026-11-01T00:00:00.000Z", "2026-11-01T00:00:00.000Z"),
            )
            conn.commit()
            conn.close()

            store = JobStore(db_path)
            courses = store.list_courses()
            self.assertEqual(len(courses), 1)
            self.assertEqual(courses[0]["name"], DEFAULT_COURSE_NAME)
            self.assertEqual(courses[0]["video_count"], 1)
            self.assertEqual(courses[0]["completed_count"], 1)

            job = store.get("legacy")
            self.assertEqual(job["course_id"], courses[0]["id"])
            self.assertEqual(job["course_name"], DEFAULT_COURSE_NAME)

            # 再次启动不应重复创建默认课程
            store_again = JobStore(db_path)
            self.assertEqual(len(store_again.list_courses()), 1)

    def test_empty_db_has_no_courses(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp) / "jobs.db")
            self.assertEqual(store.list_courses(), [])


if __name__ == "__main__":
    unittest.main()
