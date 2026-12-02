"""SQLite 存储：课程、转写任务与知识图谱。每次操作使用独立连接，线程安全。"""
import json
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
    COALESCE(MAX(j.updated_at), c.updated_at) AS last_activity,
    (SELECT COUNT(*) FROM graph_nodes gn
      WHERE gn.graph_id = (SELECT cg.id FROM course_graphs cg
                            WHERE cg.course_id = c.id AND cg.graph_type = 'knowledge')) AS graph_node_count
FROM courses c
LEFT JOIN jobs j ON j.course_id = c.id
"""


def _load_json(text, default=None):
    try:
        return json.loads(text or "")
    except (json.JSONDecodeError, TypeError):
        return {} if default is None else default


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
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS course_graphs (
                            id          TEXT PRIMARY KEY,
                            course_id   TEXT NOT NULL,
                            graph_type  TEXT NOT NULL DEFAULT 'knowledge',
                            name        TEXT NOT NULL,
                            source      TEXT NOT NULL DEFAULT '',
                            source_url  TEXT NOT NULL DEFAULT '',
                            created_at  TEXT NOT NULL,
                            updated_at  TEXT NOT NULL,
                            UNIQUE(course_id, graph_type)
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS graph_nodes (
                            id          TEXT PRIMARY KEY,
                            graph_id    TEXT NOT NULL,
                            external_id TEXT NOT NULL,
                            parent_id   TEXT,
                            name        TEXT NOT NULL,
                            node_type   TEXT NOT NULL DEFAULT 'knowledge_point',
                            level       INTEGER NOT NULL DEFAULT 1,
                            description TEXT NOT NULL DEFAULT '',
                            sort_order  INTEGER NOT NULL DEFAULT 0,
                            metadata    TEXT NOT NULL DEFAULT '{}',
                            created_at  TEXT NOT NULL,
                            updated_at  TEXT NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS graph_edges (
                            id          TEXT PRIMARY KEY,
                            graph_id    TEXT NOT NULL,
                            source_id   TEXT NOT NULL,
                            target_id   TEXT NOT NULL,
                            relation    TEXT NOT NULL DEFAULT 'related',
                            weight      REAL NOT NULL DEFAULT 1,
                            metadata    TEXT NOT NULL DEFAULT '{}',
                            created_at  TEXT NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_graph_nodes_graph ON graph_nodes(graph_id)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_graph_nodes_parent ON graph_nodes(graph_id, parent_id)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_graph_edges_graph ON graph_edges(graph_id)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_graph_edges_source ON graph_edges(source_id)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_graph_edges_target ON graph_edges(target_id)"
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS node_segments (
                            id               TEXT PRIMARY KEY,
                            graph_id         TEXT NOT NULL,
                            node_external_id TEXT NOT NULL,
                            job_id           TEXT NOT NULL,
                            segment_id       INTEGER NOT NULL,
                            start_time       REAL NOT NULL,
                            end_time         REAL NOT NULL,
                            text             TEXT NOT NULL DEFAULT '',
                            source           TEXT NOT NULL DEFAULT 'manual',
                            confidence       REAL,
                            created_at       TEXT NOT NULL,
                            UNIQUE(graph_id, node_external_id, job_id, segment_id)
                        )
                        """
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_node_segments_node "
                        "ON node_segments(graph_id, node_external_id)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_node_segments_job ON node_segments(job_id)"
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
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    graph_ids = [
                        row["id"]
                        for row in conn.execute(
                            "SELECT id FROM course_graphs WHERE course_id = ?", (course_id,)
                        ).fetchall()
                    ]
                    for graph_id in graph_ids:
                        conn.execute("DELETE FROM node_segments WHERE graph_id = ?", (graph_id,))
                        conn.execute("DELETE FROM graph_edges WHERE graph_id = ?", (graph_id,))
                        conn.execute("DELETE FROM graph_nodes WHERE graph_id = ?", (graph_id,))
                    conn.execute("DELETE FROM course_graphs WHERE course_id = ?", (course_id,))
                    conn.execute("DELETE FROM courses WHERE id = ?", (course_id,))
            finally:
                conn.close()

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

    # ---- 知识图谱 ----

    def get_graph(self, course_id: str, graph_type: str = "knowledge") -> dict | None:
        rows = self._read(
            "SELECT * FROM course_graphs WHERE course_id = ? AND graph_type = ?",
            (course_id, graph_type),
        )
        return rows[0] if rows else None

    def get_graph_summary(self, course_id: str, graph_type: str = "knowledge") -> dict | None:
        graph = self.get_graph(course_id, graph_type)
        if graph is None:
            return None
        counts = self._read(
            "SELECT (SELECT COUNT(*) FROM graph_nodes WHERE graph_id = ?) AS node_count, "
            "(SELECT COUNT(*) FROM graph_edges WHERE graph_id = ?) AS edge_count",
            (graph["id"], graph["id"]),
        )[0]
        return {**graph, **counts}

    def get_graph_data(self, course_id: str, graph_type: str = "knowledge") -> dict | None:
        graph = self.get_graph_summary(course_id, graph_type)
        if graph is None:
            return None
        nodes = self._read(
            "SELECT * FROM graph_nodes WHERE graph_id = ? ORDER BY level, sort_order, name",
            (graph["id"],),
        )
        edges = self._read(
            "SELECT * FROM graph_edges WHERE graph_id = ? ORDER BY created_at",
            (graph["id"],),
        )
        for node in nodes:
            node["metadata"] = _load_json(node.get("metadata"))
        for edge in edges:
            edge["metadata"] = _load_json(edge.get("metadata"))
        return {"graph": graph, "nodes": nodes, "edges": edges}

    def replace_graph(self, course_id: str, graph_type: str, name: str, source: str,
                      source_url: str, nodes: list[dict], edges: list[dict]) -> str:
        """整体替换课程图谱；节点使用 external_id 建立父子/边映射。"""
        now = utcnow_iso()
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    row = conn.execute(
                        "SELECT id FROM course_graphs WHERE course_id = ? AND graph_type = ?",
                        (course_id, graph_type),
                    ).fetchone()
                    if row:
                        graph_id = row["id"]
                        conn.execute("DELETE FROM graph_edges WHERE graph_id = ?", (graph_id,))
                        conn.execute("DELETE FROM graph_nodes WHERE graph_id = ?", (graph_id,))
                        conn.execute(
                            "UPDATE course_graphs SET name = ?, source = ?, source_url = ?, "
                            "updated_at = ? WHERE id = ?",
                            (name, source, source_url, now, graph_id),
                        )
                    else:
                        graph_id = uuid.uuid4().hex
                        conn.execute(
                            "INSERT INTO course_graphs (id, course_id, graph_type, name, source, "
                            "source_url, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (graph_id, course_id, graph_type, name, source, source_url, now, now),
                        )

                    id_map = {}
                    for node in nodes:
                        internal_id = uuid.uuid4().hex
                        id_map[node["external_id"]] = internal_id
                        conn.execute(
                            "INSERT INTO graph_nodes (id, graph_id, external_id, parent_id, name, "
                            "node_type, level, description, sort_order, metadata, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                internal_id, graph_id, node["external_id"], None, node["name"],
                                node["node_type"], node["level"], node["description"],
                                node["sort_order"],
                                json.dumps(node["metadata"], ensure_ascii=False), now, now,
                            ),
                        )
                    for node in nodes:
                        parent_external = node.get("parent_external_id")
                        if parent_external:
                            conn.execute(
                                "UPDATE graph_nodes SET parent_id = ? WHERE id = ?",
                                (id_map[parent_external], id_map[node["external_id"]]),
                            )
                    for edge in edges:
                        conn.execute(
                            "INSERT INTO graph_edges (id, graph_id, source_id, target_id, relation, "
                            "weight, metadata, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                uuid.uuid4().hex, graph_id,
                                id_map[edge["source"]], id_map[edge["target"]],
                                edge["relation"], edge["weight"],
                                json.dumps(edge["metadata"], ensure_ascii=False), now,
                            ),
                        )
                    # 复用 stable external_id 保留节点关联的视频片段；清理已消失节点
                    external_ids = [node["external_id"] for node in nodes]
                    if external_ids:
                        placeholders = ",".join("?" for _ in external_ids)
                        conn.execute(
                            f"DELETE FROM node_segments WHERE graph_id = ? "
                            f"AND node_external_id NOT IN ({placeholders})",
                            (graph_id, *external_ids),
                        )
                    else:
                        conn.execute("DELETE FROM node_segments WHERE graph_id = ?", (graph_id,))
                return graph_id
            finally:
                conn.close()

    def get_graph_node(self, graph_id: str, external_id: str) -> dict | None:
        rows = self._read(
            "SELECT * FROM graph_nodes WHERE graph_id = ? AND external_id = ?",
            (graph_id, external_id),
        )
        return rows[0] if rows else None

    def list_node_links(self, graph_id: str, external_id: str) -> list[dict]:
        return self._read(
            "SELECT ns.*, j.original_name AS job_name, j.duration AS job_duration "
            "FROM node_segments ns LEFT JOIN jobs j ON j.id = ns.job_id "
            "WHERE ns.graph_id = ? AND ns.node_external_id = ? "
            "ORDER BY ns.start_time, ns.created_at",
            (graph_id, external_id),
        )

    def create_node_link(self, graph_id: str, external_id: str, job_id: str,
                         segment_id: int, start_time: float, end_time: float,
                         text: str, source: str = "manual") -> dict:
        now = utcnow_iso()
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        "INSERT OR IGNORE INTO node_segments (id, graph_id, node_external_id, "
                        "job_id, segment_id, start_time, end_time, text, source, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (uuid.uuid4().hex, graph_id, external_id, job_id, segment_id,
                         start_time, end_time, text, source, now),
                    )
                    row = conn.execute(
                        "SELECT * FROM node_segments WHERE graph_id = ? AND "
                        "node_external_id = ? AND job_id = ? AND segment_id = ?",
                        (graph_id, external_id, job_id, segment_id),
                    ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def get_node_link(self, link_id: str) -> dict | None:
        rows = self._read(
            "SELECT ns.*, j.original_name AS job_name, j.duration AS job_duration "
            "FROM node_segments ns LEFT JOIN jobs j ON j.id = ns.job_id "
            "WHERE ns.id = ?",
            (link_id,),
        )
        return rows[0] if rows else None

    def list_job_links(self, job_id: str) -> list[dict]:
        return self._read(
            "SELECT ns.*, gn.name AS node_name, j.original_name AS job_name "
            "FROM node_segments ns "
            "LEFT JOIN graph_nodes gn ON gn.graph_id = ns.graph_id "
            "AND gn.external_id = ns.node_external_id "
            "LEFT JOIN jobs j ON j.id = ns.job_id "
            "WHERE ns.job_id = ? ORDER BY ns.created_at",
            (job_id,),
        )

    def graph_node_external_ids(self, graph_id: str) -> set[str]:
        rows = self._read(
            "SELECT external_id FROM graph_nodes WHERE graph_id = ?", (graph_id,)
        )
        return {row["external_id"] for row in rows}

    def move_job_with_links(self, job_id: str, target_course_id: str,
                            link_policy: str, target_graph_id: str | None = None) -> dict:
        """移动视频并按策略处理知识点关联；视频与关联在同一个事务内变更。"""
        stats = {"links_total": 0, "links_moved": 0, "links_dropped": 0, "links_kept": 0}
        now = utcnow_iso()
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    rows = conn.execute(
                        "SELECT id, graph_id, node_external_id FROM node_segments "
                        "WHERE job_id = ?",
                        (job_id,),
                    ).fetchall()
                    stats["links_total"] = len(rows)

                    if link_policy == "drop":
                        conn.execute("DELETE FROM node_segments WHERE job_id = ?", (job_id,))
                        stats["links_dropped"] = len(rows)
                    elif link_policy == "move":
                        target_ids = {
                            row["external_id"]
                            for row in conn.execute(
                                "SELECT external_id FROM graph_nodes WHERE graph_id = ?",
                                (target_graph_id,),
                            ).fetchall()
                        }
                        for row in rows:
                            if row["node_external_id"] in target_ids:
                                cursor = conn.execute(
                                    "UPDATE OR IGNORE node_segments SET graph_id = ? WHERE id = ?",
                                    (target_graph_id, row["id"]),
                                )
                                if cursor.rowcount:
                                    stats["links_moved"] += 1
                                else:
                                    # 目标图谱已有相同关联，删除旧记录
                                    conn.execute(
                                        "DELETE FROM node_segments WHERE id = ?", (row["id"],)
                                    )
                                    stats["links_dropped"] += 1
                            else:
                                conn.execute(
                                    "DELETE FROM node_segments WHERE id = ?", (row["id"],)
                                )
                                stats["links_dropped"] += 1
                    else:
                        stats["links_kept"] = len(rows)

                    conn.execute(
                        "UPDATE jobs SET course_id = ?, updated_at = ? WHERE id = ?",
                        (target_course_id, now, job_id),
                    )
                return stats
            finally:
                conn.close()

    def replace_auto_links(self, job_id: str, graph_id: str, links: list[dict]) -> int:
        """替换该视频的自动关联；手动关联保留。返回实际新增条数。"""
        now = utcnow_iso()
        inserted = 0
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        "DELETE FROM node_segments WHERE job_id = ? AND graph_id = ? "
                        "AND source = 'auto'",
                        (job_id, graph_id),
                    )
                    for link in links:
                        cursor = conn.execute(
                            "INSERT OR IGNORE INTO node_segments (id, graph_id, node_external_id, "
                            "job_id, segment_id, start_time, end_time, text, source, confidence, "
                            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'auto', ?, ?)",
                            (
                                uuid.uuid4().hex, graph_id, link["node_external_id"], job_id,
                                link["segment_id"], link["start_time"], link["end_time"],
                                link["text"], link.get("confidence"), now,
                            ),
                        )
                        inserted += cursor.rowcount
                return inserted
            finally:
                conn.close()

    def delete_node_link(self, graph_id: str, external_id: str, link_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    cursor = conn.execute(
                        "DELETE FROM node_segments WHERE id = ? AND graph_id = ? "
                        "AND node_external_id = ?",
                        (link_id, graph_id, external_id),
                    )
                    return cursor.rowcount > 0
            finally:
                conn.close()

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
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute("DELETE FROM node_segments WHERE job_id = ?", (job_id,))
                    conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            finally:
                conn.close()
