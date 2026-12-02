"""API 全流程测试（使用模拟转写，无需真实密钥）。"""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_matcher import AIMatcherError  # noqa: E402
from app import create_app  # noqa: E402
from config import Config  # noqa: E402


def make_test_video(path: Path, seconds: int = 3, with_audio: bool = True) -> None:
    """生成带正弦音轨的测试视频。"""
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=320x240:rate=15"]
    if with_audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                 "-c:a", "aac", "-shortest"]
    else:
        args += ["-an"]
    args += ["-c:v", "mpeg4", "-q:v", "5", str(path)]
    subprocess.run(args, check=True, capture_output=True)


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        config = Config(base_dir=self.root, project_dir=self.root)
        config.storage_dir = self.root / "storage"
        config.database_path = self.root / "storage" / "jobs.db"
        config.enable_mock_provider = True
        config.worker_count = 2
        # 测试不依赖本地 .env 中的真实密钥
        config.xfyun_app_id = config.xfyun_api_key = config.xfyun_api_secret = ""
        config.tencent_secret_id = config.tencent_secret_key = ""
        config.ai_provider = ""
        config.ai_api_key = ""
        config.ai_base_url = ""
        config.ai_model = ""
        self.app = create_app(config)
        self.client = self.app.test_client()
        resp = self.client.post(
            "/api/courses", json={"name": "测试课程", "description": "测试用课程"}
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        self.course_id = resp.get_json()["id"]

    def tearDown(self):
        manager = self.app.extensions["manager"]
        manager.shutdown()
        self.tmp.cleanup()

    def _upload(self, video: Path, provider: str = "mock",
                course_id: str | None = None) -> dict:
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, video.name), "provider": provider,
                      "course_id": course_id or self.course_id},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp.status_code, 202, resp.get_json())
        return resp.get_json()

    def _wait_complete(self, job_id: str, timeout: float = 60.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.client.get(f"/api/transcriptions/{job_id}").get_json()
            if job["status"] in ("completed", "failed"):
                return job
            time.sleep(0.2)
        self.fail("任务超时未完成")

    def test_full_flow(self):
        video = self.root / "test.mp4"
        make_test_video(video, seconds=3)
        job = self._upload(video)
        self.assertEqual(job["status"], "pending")
        self.assertEqual(job["original_name"], "test.mp4")
        self.assertEqual(job["course_id"], self.course_id)
        self.assertEqual(job["course_name"], "测试课程")

        done = self._wait_complete(job["id"])
        self.assertEqual(done["status"], "completed", done)
        self.assertGreater(done["duration"] or 0, 0)

        # 结果：带时间轴的文字稿
        result = self.client.get(f"/api/transcriptions/{job['id']}/result")
        self.assertEqual(result.status_code, 200)
        segments = result.get_json()["segments"]
        self.assertGreaterEqual(len(segments), 1)
        self.assertLessEqual(segments[0]["start"], segments[-1]["end"])
        self.assertTrue(segments[0]["text"])

        # 导出三种格式
        for fmt in ("srt", "vtt", "txt"):
            resp = self.client.get(f"/api/transcriptions/{job['id']}/export?format={fmt}")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("attachment", resp.headers["Content-Disposition"])

        # 视频回放，支持 Range
        resp = self.client.get(f"/api/transcriptions/{job['id']}/video")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
        partial = self.client.get(
            f"/api/transcriptions/{job['id']}/video", headers={"Range": "bytes=0-99"}
        )
        self.assertEqual(partial.status_code, 206)

        # 已完成任务不允许重试
        self.assertEqual(
            self.client.post(f"/api/transcriptions/{job['id']}/retry").status_code, 409
        )

        # 课程统计与按课程过滤
        course = self.client.get(f"/api/courses/{self.course_id}").get_json()
        self.assertEqual(course["video_count"], 1)
        self.assertEqual(course["completed_count"], 1)
        self.assertGreater(course["total_duration"], 0)
        self.assertEqual(
            len(self.client.get(f"/api/transcriptions?course_id={self.course_id}").get_json()), 1
        )

        # 列表与删除
        jobs = self.client.get("/api/transcriptions").get_json()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(self.client.delete(f"/api/transcriptions/{job['id']}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/transcriptions/{job['id']}").status_code, 404)

    def test_export_with_chinese_filename(self):
        video = self.root / "线性代数.mp4"
        make_test_video(video, seconds=2)
        job = self._upload(video)
        self._wait_complete(job["id"])
        resp = self.client.get(f"/api/transcriptions/{job['id']}/export?format=srt")
        self.assertEqual(resp.status_code, 200)
        disposition = resp.headers["Content-Disposition"]
        self.assertIn("filename*=UTF-8''", disposition)
        self.assertIn("%E7%BA%BF%E6%80%A7", disposition)  # “线性”
        self.assertIn("-->", resp.get_data(as_text=True))

    def test_retry_failed_job(self):
        video = self.root / "retry.mp4"
        make_test_video(video, seconds=2)
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, "retry.mp4"), "provider": "mock",
                      "course_id": self.course_id, "options": '{"fail": true}'},
                content_type="multipart/form-data",
            )
        job = resp.get_json()
        self.assertEqual(self._wait_complete(job["id"])["status"], "failed")

        resp = self.client.post(f"/api/transcriptions/{job['id']}/retry")
        self.assertEqual(resp.status_code, 202, resp.get_json())
        self.assertEqual(resp.get_json()["status"], "pending")
        self.assertIsNone(resp.get_json()["error"])

        # 复用原视频重跑，options 保留，因此仍会失败——验证任务确实被重新执行
        self.assertEqual(self._wait_complete(job["id"])["status"], "failed")
        # 不存在的任务
        self.assertEqual(
            self.client.post("/api/transcriptions/nope/retry").status_code, 404
        )

    def test_upload_validations(self):
        # 缺文件
        resp = self.client.post("/api/transcriptions", data={"provider": "mock"})
        self.assertEqual(resp.status_code, 400)
        # 未知服务商
        video = self.root / "t.mp4"
        make_test_video(video, seconds=1)
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, "t.mp4"), "provider": "xfyun",
                      "course_id": self.course_id},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp.status_code, 400)
        # 缺少课程 / 课程不存在
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, "t.mp4"), "provider": "mock"},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp.status_code, 400)
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, "t.mp4"), "provider": "mock", "course_id": "nope"},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp.status_code, 400)
        # 无音轨视频
        silent = self.root / "silent.mp4"
        make_test_video(silent, seconds=1, with_audio=False)
        with open(silent, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, "silent.mp4"), "provider": "mock",
                      "course_id": self.course_id},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp.status_code, 400)

    def test_config_endpoint(self):
        data = self.client.get("/api/config").get_json()
        self.assertEqual(data["max_upload_mb"], 2048)
        by_id = {p["id"]: p for p in data["providers"]}
        self.assertTrue(by_id["mock"]["configured"])
        self.assertFalse(by_id["xfyun"]["configured"])
        self.assertFalse(by_id["tencent"]["configured"])
        self.assertFalse(data["ai"]["configured"])
        self.assertEqual(data["ai"]["provider"], "openai-compatible")
        self.assertEqual(
            self.client.post("/api/transcriptions/nope/auto-link").status_code, 503
        )

    def test_course_crud_and_cascade(self):
        # 创建
        resp = self.client.post(
            "/api/courses", json={"name": "线性代数", "description": "课程描述"}
        )
        self.assertEqual(resp.status_code, 201)
        course = resp.get_json()
        self.assertEqual(course["name"], "线性代数")
        self.assertEqual(course["video_count"], 0)
        # 校验
        self.assertEqual(self.client.post("/api/courses", json={"name": "  "}).status_code, 400)
        self.assertEqual(
            self.client.post("/api/courses", json={"name": "x" * 101}).status_code, 400
        )
        self.assertEqual(
            self.client.post("/api/courses", json={"name": "x", "description": "y" * 501}).status_code,
            400,
        )
        # 更新
        resp = self.client.patch(
            f"/api/courses/{course['id']}", json={"name": "线性代数（上）"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["name"], "线性代数（上）")
        self.assertEqual(self.client.patch("/api/courses/nope", json={"name": "x"}).status_code, 404)
        # 上传视频并等待完成
        video = self.root / "lesson.mp4"
        make_test_video(video, seconds=2)
        job = self._upload(video, course_id=course["id"])
        self._wait_complete(job["id"])
        detail = self.client.get(f"/api/courses/{course['id']}").get_json()
        self.assertEqual(detail["video_count"], 1)
        self.assertEqual(detail["completed_count"], 1)
        self.assertGreater(detail["total_duration"], 0)
        # 按课程过滤
        self.assertEqual(
            len(self.client.get(f"/api/transcriptions?course_id={course['id']}").get_json()), 1
        )
        self.assertEqual(
            len(self.client.get(f"/api/transcriptions?course_id={self.course_id}").get_json()), 0
        )
        # 级联删除课程与视频文件
        job_dir = self.app.config["APP_CONFIG"].job_dir(job["id"])
        self.assertTrue(job_dir.exists())
        resp = self.client.delete(f"/api/courses/{course['id']}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["deleted_videos"], 1)
        self.assertFalse(job_dir.exists())
        self.assertEqual(self.client.get(f"/api/courses/{course['id']}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/transcriptions/{job['id']}").status_code, 404)
        self.assertEqual(self.client.delete("/api/courses/nope").status_code, 404)

    def test_move_job_between_courses(self):
        target = self.client.post(
            "/api/courses", json={"name": "目标课程"}
        ).get_json()
        video = self.root / "move.mp4"
        make_test_video(video, seconds=2)
        job = self._upload(video)
        self._wait_complete(job["id"])

        resp = self.client.patch(
            f"/api/transcriptions/{job['id']}", json={"course_id": target["id"]}
        )
        self.assertEqual(resp.status_code, 200, resp.get_json())
        moved = resp.get_json()
        self.assertEqual(moved["course_id"], target["id"])
        self.assertEqual(moved["course_name"], "目标课程")

        source = self.client.get(f"/api/courses/{self.course_id}").get_json()
        destination = self.client.get(f"/api/courses/{target['id']}").get_json()
        self.assertEqual(source["video_count"], 0)
        self.assertEqual(destination["video_count"], 1)
        self.assertEqual(destination["completed_count"], 1)
        self.assertEqual(
            len(self.client.get(f"/api/transcriptions?course_id={target['id']}").get_json()), 1
        )
        self.assertEqual(
            len(self.client.get(f"/api/transcriptions?course_id={self.course_id}").get_json()), 0
        )

        # 同课程重复移动保持幂等
        again = self.client.patch(
            f"/api/transcriptions/{job['id']}", json={"course_id": target["id"]}
        )
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.get_json()["course_id"], target["id"])
        # 参数校验
        self.assertEqual(
            self.client.patch(
                f"/api/transcriptions/{job['id']}", json={"course_id": "nope"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch(f"/api/transcriptions/{job['id']}", json={}).status_code, 400
        )
        self.assertEqual(
            self.client.patch(
                "/api/transcriptions/nope", json={"course_id": target["id"]}
            ).status_code,
            404,
        )

    @staticmethod
    def _graph_payload() -> dict:
        return {
            "version": 1,
            "graph": {"type": "knowledge", "name": "线性代数知识图谱", "source": "test"},
            "nodes": [
                {"id": "root", "name": "线性代数", "level": 1, "type": "course"},
                {"id": "ch1", "parent_id": "root", "name": "行列式", "level": 2, "type": "chapter"},
                {"id": "p1", "parent_id": "ch1", "name": "二阶行列式", "level": 4,
                 "description": "二阶行列式的定义",
                 "metadata": {"hasResource": 1, "masteryValue": 0.5}},
            ],
            "edges": [
                {"source": "p1", "target": "ch1", "relation": "related", "weight": 0.8}
            ],
        }

    def test_graph_import_and_fetch(self):
        resp = self.client.post(
            f"/api/courses/{self.course_id}/graph/import", json=self._graph_payload()
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        body = resp.get_json()
        self.assertEqual(body["nodes"], 3)
        self.assertEqual(body["edges"], 1)
        self.assertEqual(body["graph"]["node_count"], 3)
        self.assertEqual(body["graph"]["edge_count"], 1)

        graph = self.client.get(f"/api/courses/{self.course_id}/graph").get_json()
        self.assertEqual(graph["graph"]["name"], "线性代数知识图谱")
        self.assertEqual(graph["graph"]["source"], "test")
        nodes = {n["external_id"]: n for n in graph["nodes"]}
        self.assertEqual(nodes["root"]["node_type"], "course")
        self.assertEqual(nodes["ch1"]["node_type"], "chapter")
        self.assertEqual(nodes["p1"]["node_type"], "knowledge_point")
        self.assertIsNone(nodes["root"]["parent_id"])
        self.assertEqual(nodes["ch1"]["parent_id"], nodes["root"]["id"])
        self.assertEqual(nodes["p1"]["parent_id"], nodes["ch1"]["id"])
        self.assertEqual(nodes["p1"]["metadata"]["hasResource"], 1)
        edge = graph["edges"][0]
        self.assertEqual(edge["source_id"], nodes["p1"]["id"])
        self.assertEqual(edge["target_id"], nodes["ch1"]["id"])
        self.assertEqual(edge["relation"], "related")

        detail = self.client.get(f"/api/courses/{self.course_id}").get_json()
        self.assertEqual(detail["graph"]["node_count"], 3)
        self.assertEqual(detail["graph_node_count"], 3)
        courses = self.client.get("/api/courses").get_json()
        row = next(c for c in courses if c["id"] == self.course_id)
        self.assertEqual(row["graph_node_count"], 3)

        # 重新导入会整体替换旧图谱
        replacement = {
            "graph": {"name": "小图谱"},
            "nodes": [{"id": "only", "name": "唯一节点"}],
            "edges": [],
        }
        resp = self.client.post(
            f"/api/courses/{self.course_id}/graph/import", json=replacement
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        graph2 = self.client.get(f"/api/courses/{self.course_id}/graph").get_json()
        self.assertEqual(len(graph2["nodes"]), 1)
        self.assertEqual(graph2["nodes"][0]["level"], 1)
        self.assertEqual(graph2["nodes"][0]["node_type"], "course")
        self.assertEqual(graph2["graph"]["edge_count"], 0)

    def test_graph_import_validation(self):
        url = f"/api/courses/{self.course_id}/graph/import"
        cases = [
            ({"nodes": []}, "nodes 不能为空"),
            ({"graph": {"type": "bad"}, "nodes": [{"id": "a", "name": "A"}]}, "不支持的图谱类型"),
            ({"nodes": [{"name": "x"}]}, "缺少 id"),
            ({"nodes": [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]}, "重复"),
            ({"nodes": [{"id": "a", "name": "A", "parent_id": "nope"}]}, "父节点不存在"),
            ({"nodes": [{"id": "a", "name": "A", "parent_id": "b"},
                        {"id": "b", "name": "B", "parent_id": "a"}]}, "循环"),
            ({"nodes": [{"id": "a", "name": "A"}],
              "edges": [{"source": "a", "target": "nope"}]}, "不存在的节点"),
            ({"nodes": [{"id": "a", "name": "A"}],
              "edges": [{"source": "a", "target": "a"}]}, "自环"),
        ]
        for payload, needle in cases:
            resp = self.client.post(url, json=payload)
            self.assertEqual(resp.status_code, 400, (payload, resp.get_json()))
            self.assertIn(needle, resp.get_json()["error"])

        self.assertEqual(self.client.get(f"/api/courses/{self.course_id}/graph").status_code, 404)
        resp = self.client.post(
            "/api/courses/nope/graph/import",
            json={"nodes": [{"id": "a", "name": "A"}]},
        )
        self.assertEqual(resp.status_code, 404)

    def test_node_segment_links(self):
        graph_url = f"/api/courses/{self.course_id}/graph/import"
        self.assertEqual(self.client.post(graph_url, json=self._graph_payload()).status_code, 201)
        graph = self.client.get(f"/api/courses/{self.course_id}/graph").get_json()["graph"]

        video = self.root / "link.mp4"
        make_test_video(video, seconds=2)
        job = self._upload(video)
        self._wait_complete(job["id"])
        result = self.client.get(f"/api/transcriptions/{job['id']}/result").get_json()
        segment = result["segments"][0]

        url = f"/api/courses/{self.course_id}/graph/nodes/p1/links"
        resp = self.client.post(url, json={"job_id": job["id"], "segment_id": 0})
        self.assertEqual(resp.status_code, 201, resp.get_json())
        link = resp.get_json()
        self.assertEqual(link["job_id"], job["id"])
        self.assertEqual(link["job_name"], "link.mp4")
        self.assertEqual(link["text"], segment["text"])
        self.assertAlmostEqual(link["start_time"], segment["start"], places=2)
        self.assertAlmostEqual(link["end_time"], segment["end"], places=2)

        self.assertEqual(len(self.client.get(url).get_json()["links"]), 1)
        # 重复关联幂等
        self.client.post(url, json={"job_id": job["id"], "segment_id": 0})
        self.assertEqual(len(self.client.get(url).get_json()["links"]), 1)
        # 重新导入相同 external_id 图谱，关联保留
        self.client.post(graph_url, json=self._graph_payload())
        self.assertEqual(len(self.client.get(url).get_json()["links"]), 1)

        # 重新导入不含 p1 的图谱，对应关联被清理
        replacement = {
            "graph": {"name": "替换图谱"},
            "nodes": [{"id": "root", "name": "线性代数"}],
            "edges": [],
        }
        self.client.post(graph_url, json=replacement)
        store = self.app.extensions["store"]
        self.assertEqual(store.list_node_links(graph["id"], "p1"), [])

        # 恢复图谱后重新关联，测试删除
        self.client.post(graph_url, json=self._graph_payload())
        resp = self.client.post(url, json={"job_id": job["id"], "segment_id": 0})
        link = resp.get_json()
        self.assertEqual(self.client.delete(f"{url}/{link['id']}").status_code, 200)
        self.assertEqual(len(self.client.get(url).get_json()["links"]), 0)
        self.assertEqual(self.client.delete(f"{url}/{link['id']}").status_code, 404)

        # 参数校验
        self.assertEqual(
            self.client.post(url, json={"job_id": job["id"], "segment_id": 99}).status_code, 400
        )
        self.assertEqual(
            self.client.post(url, json={"job_id": "nope", "segment_id": 0}).status_code, 404
        )
        self.assertEqual(
            self.client.post(
                f"/api/courses/{self.course_id}/graph/nodes/nope/links",
                json={"job_id": job["id"], "segment_id": 0},
            ).status_code,
            404,
        )
        other = self.client.post("/api/courses", json={"name": "其他课程"}).get_json()
        other_video = self.root / "other.mp4"
        make_test_video(other_video, seconds=2)
        other_job = self._upload(other_video, course_id=other["id"])
        self._wait_complete(other_job["id"])
        self.assertEqual(
            self.client.post(
                url, json={"job_id": other_job["id"], "segment_id": 0}
            ).status_code,
            400,
        )

        # 删除视频会清理其关联
        self.client.post(url, json={"job_id": job["id"], "segment_id": 0})
        self.assertEqual(len(self.client.get(url).get_json()["links"]), 1)
        self.assertEqual(self.client.delete(f"/api/transcriptions/{job['id']}").status_code, 200)
        self.assertEqual(store.list_node_links(graph["id"], "p1"), [])

    def test_move_job_link_policies(self):
        graph_a = {
            "graph": {"name": "A 图谱"},
            "nodes": [
                {"id": "root", "name": "根"},
                {"id": "p1", "parent_id": "root", "name": "知识点1",
                 "level": 4, "type": "knowledge_point"},
                {"id": "p2", "parent_id": "root", "name": "知识点2",
                 "level": 4, "type": "knowledge_point"},
            ],
            "edges": [],
        }
        graph_b = {
            "graph": {"name": "B 图谱"},
            "nodes": [
                {"id": "root", "name": "根"},
                {"id": "p1", "parent_id": "root", "name": "知识点1",
                 "level": 4, "type": "knowledge_point"},
            ],
            "edges": [],
        }
        self.client.post(
            f"/api/courses/{self.course_id}/graph/import", json=graph_a
        )
        target = self.client.post("/api/courses", json={"name": "目标课程B"}).get_json()
        self.client.post(
            f"/api/courses/{target['id']}/graph/import", json=graph_b
        )
        no_graph = self.client.post("/api/courses", json={"name": "无图谱课程"}).get_json()

        video = self.root / "move-links.mp4"
        make_test_video(video, seconds=2)
        job = self._upload(video)
        self._wait_complete(job["id"])
        for node_id in ("p1", "p2"):
            resp = self.client.post(
                f"/api/courses/{self.course_id}/graph/nodes/{node_id}/links",
                json={"job_id": job["id"], "segment_id": 0},
            )
            self.assertEqual(resp.status_code, 201, resp.get_json())

        preview = self.client.get(
            f"/api/transcriptions/{job['id']}/move-preview?course_id={target['id']}"
        ).get_json()
        self.assertEqual(preview["links_total"], 2)
        self.assertEqual(preview["links_matched"], 1)
        self.assertEqual(preview["links_unmatched"], 1)
        self.assertTrue(preview["target_has_graph"])
        self.assertEqual(preview["target_graph"]["node_count"], 2)

        preview_empty = self.client.get(
            f"/api/transcriptions/{job['id']}/move-preview?course_id={no_graph['id']}"
        ).get_json()
        self.assertFalse(preview_empty["target_has_graph"])
        self.assertEqual(preview_empty["links_matched"], 0)
        self.assertEqual(preview_empty["links_unmatched"], 2)
        resp = self.client.patch(
            f"/api/transcriptions/{job['id']}",
            json={"course_id": no_graph["id"], "link_policy": "move"},
        )
        self.assertEqual(resp.status_code, 400)

        # keep：关联留在原课程图谱
        resp = self.client.patch(
            f"/api/transcriptions/{job['id']}",
            json={"course_id": target["id"], "link_policy": "keep"},
        )
        self.assertEqual(resp.status_code, 200, resp.get_json())
        body = resp.get_json()
        self.assertEqual(body["links_total"], 2)
        self.assertEqual(body["links_kept"], 2)
        self.assertEqual(
            len(self.client.get(
                f"/api/courses/{self.course_id}/graph/nodes/p1/links"
            ).get_json()["links"]), 1
        )
        self.assertEqual(
            len(self.client.get(
                f"/api/courses/{target['id']}/graph/nodes/p1/links"
            ).get_json()["links"]), 0
        )

        # move：迁移 p1，删除无法匹配的 p2
        resp = self.client.patch(
            f"/api/transcriptions/{job['id']}",
            json={"course_id": target["id"], "link_policy": "move"},
        )
        self.assertEqual(resp.status_code, 200, resp.get_json())
        body = resp.get_json()
        self.assertEqual(body["links_moved"], 1)
        self.assertEqual(body["links_dropped"], 1)
        self.assertEqual(
            len(self.client.get(
                f"/api/courses/{self.course_id}/graph/nodes/p1/links"
            ).get_json()["links"]), 0
        )
        self.assertEqual(
            len(self.client.get(
                f"/api/courses/{target['id']}/graph/nodes/p1/links"
            ).get_json()["links"]), 1
        )

        # drop：清空关联
        resp = self.client.patch(
            f"/api/transcriptions/{job['id']}",
            json={"course_id": self.course_id, "link_policy": "drop"},
        )
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(resp.get_json()["links_dropped"], 1)
        self.assertEqual(
            len(self.client.get(
                f"/api/courses/{target['id']}/graph/nodes/p1/links"
            ).get_json()["links"]), 0
        )

        self.assertEqual(
            self.client.patch(
                f"/api/transcriptions/{job['id']}",
                json={"course_id": target["id"], "link_policy": "bad"},
            ).status_code,
            400,
        )

    def test_auto_link_with_ai(self):
        self.client.post(
            f"/api/courses/{self.course_id}/graph/import", json=self._graph_payload()
        )
        video = self.root / "auto.mp4"
        make_test_video(video, seconds=2)
        job = self._upload(video)
        self._wait_complete(job["id"])

        config = self.app.config["APP_CONFIG"]
        config.ai_provider = "openai-compatible"
        config.ai_api_key = "test-key"
        config.ai_base_url = "http://127.0.0.1:1/v1"
        config.ai_model = "test-model"

        p1_url = f"/api/courses/{self.course_id}/graph/nodes/p1/links"
        ch1_url = f"/api/courses/{self.course_id}/graph/nodes/ch1/links"
        # 先建立一条手动关联，AI 运行时应保留
        resp = self.client.post(p1_url, json={"job_id": job["id"], "segment_id": 0})
        self.assertEqual(resp.status_code, 201)

        ai_result = {
            "matches": [
                {"node_id": "p1", "segment_ids": [0], "confidence": 0.9},
                {"node_id": "ch1", "segment_ids": [0], "confidence": 0.7},
            ],
            "model": "test-model",
            "usage": {"total_tokens": 100},
        }
        with patch("app.match_knowledge_points", return_value=ai_result):
            resp = self.client.post(f"/api/transcriptions/{job['id']}/auto-link")
        self.assertEqual(resp.status_code, 200, resp.get_json())
        body = resp.get_json()
        self.assertEqual(body["matched_nodes"], 2)
        self.assertEqual(body["links"], 1)  # p1 已手动关联，ch1 为新增
        p1_links = self.client.get(p1_url).get_json()["links"]
        self.assertEqual(len(p1_links), 1)
        self.assertEqual(p1_links[0]["source"], "manual")
        ch1_links = self.client.get(ch1_url).get_json()["links"]
        self.assertEqual(len(ch1_links), 1)
        self.assertEqual(ch1_links[0]["source"], "auto")
        self.assertEqual(ch1_links[0]["confidence"], 0.7)

        # 重新运行只匹配 p1：ch1 的自动关联被清理，p1 手动关联保留
        ai_result2 = {
            "matches": [{"node_id": "p1", "segment_ids": [0], "confidence": 0.8}],
            "model": "test-model",
            "usage": {},
        }
        with patch("app.match_knowledge_points", return_value=ai_result2):
            resp = self.client.post(f"/api/transcriptions/{job['id']}/auto-link")
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(len(self.client.get(p1_url).get_json()["links"]), 1)
        self.assertEqual(len(self.client.get(ch1_url).get_json()["links"]), 0)

        # AI 返回无效节点/片段时不破坏现有数据
        invalid = {"matches": [{"node_id": "nope", "segment_ids": [999]}], "model": "test"}
        with patch("app.match_knowledge_points", return_value=invalid):
            resp = self.client.post(f"/api/transcriptions/{job['id']}/auto-link")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["links"], 0)
        self.assertEqual(len(self.client.get(p1_url).get_json()["links"]), 1)

        # AI 调用失败返回 502
        with patch(
            "app.match_knowledge_points", side_effect=AIMatcherError("AI down")
        ):
            resp = self.client.post(f"/api/transcriptions/{job['id']}/auto-link")
        self.assertEqual(resp.status_code, 502)
        self.assertIn("AI down", resp.get_json()["error"])

    def test_delete_course_blocked_when_active(self):
        store = self.app.extensions["store"]
        store.create(
            id="activejob", course_id=self.course_id, original_name="active.mp4",
            provider="mock", options="{}", video_filename="source.mp4",
            audio_filename="audio.wav",
        )
        resp = self.client.delete(f"/api/courses/{self.course_id}")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("正在处理", resp.get_json()["error"])

    def test_failed_job(self):
        video = self.root / "fail.mp4"
        make_test_video(video, seconds=2)
        with open(video, "rb") as f:
            resp = self.client.post(
                "/api/transcriptions",
                data={"file": (f, "fail.mp4"), "provider": "mock",
                      "course_id": self.course_id, "options": '{"fail": true}'},
                content_type="multipart/form-data",
            )
        job = resp.get_json()
        done = self._wait_complete(job["id"])
        self.assertEqual(done["status"], "failed")
        self.assertIn("模拟失败", done["error"])
        self.assertEqual(
            self.client.get(f"/api/transcriptions/{job['id']}/result").status_code, 409
        )


if __name__ == "__main__":
    unittest.main()
