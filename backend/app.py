"""Flask 入口：视频上传、任务查询、结果/字幕导出、视频回放。

运行：cd backend && python app.py
"""
import json
import logging
import mimetypes
import shutil
import uuid
from pathlib import Path
from urllib.parse import quote

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from flask_cors import CORS
from werkzeug.utils import safe_join

import media
from ai_matcher import AIMatcherError, match_knowledge_points
from config import Config
from db import JobStore
from jobs import JobManager
from providers import build_providers, provider_info
from utils import segments_to_srt, segments_to_txt, segments_to_vtt

ALLOWED_VIDEO_EXTS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv", ".wmv",
    ".m4v", ".ts", ".mpg", ".mpeg", ".3gp", ".rmvb",
}
EXPORT_FORMATS = {"srt": segments_to_srt, "vtt": segments_to_vtt, "txt": segments_to_txt}
GRAPH_TYPES = {"knowledge", "ability", "question"}
MAX_GRAPH_NODES = 5000
MAX_GRAPH_EDGES = 20000
MAX_GRAPH_JSON_BYTES = 20 * 1024 * 1024
MAX_NODE_METADATA_BYTES = 10 * 1024
MAX_EDGE_METADATA_BYTES = 5 * 1024


def _public(job: dict) -> dict:
    """任务对外视图（不含 result 大字段与文件路径）。"""
    has_result = bool(job.get("result"))
    return {
        "id": job["id"],
        "course_id": job.get("course_id"),
        "course_name": job.get("course_name"),
        "original_name": job["original_name"],
        "provider": job["provider"],
        "status": job["status"],
        "progress": round(job["progress"] or 0, 1),
        "message": job["message"] or "",
        "error": job["error"],
        "duration": job["duration"],
        "has_result": has_result,
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
    }


def _course_public(course: dict) -> dict:
    return {
        "id": course["id"],
        "name": course["name"],
        "description": course.get("description") or "",
        "video_count": int(course.get("video_count") or 0),
        "completed_count": int(course.get("completed_count") or 0),
        "active_count": int(course.get("active_count") or 0),
        "failed_count": int(course.get("failed_count") or 0),
        "total_duration": round(course.get("total_duration") or 0, 1),
        "graph_node_count": int(course.get("graph_node_count") or 0),
        "last_activity": course.get("last_activity") or course["updated_at"],
        "created_at": course["created_at"],
        "updated_at": course["updated_at"],
    }


def _graph_summary_public(graph: dict | None) -> dict | None:
    if graph is None:
        return None
    return {
        "id": graph["id"],
        "type": graph["graph_type"],
        "name": graph["name"],
        "source": graph.get("source") or "",
        "source_url": graph.get("source_url") or "",
        "node_count": int(graph.get("node_count") or 0),
        "edge_count": int(graph.get("edge_count") or 0),
        "created_at": graph["created_at"],
        "updated_at": graph["updated_at"],
    }


def _infer_node_type(level: int) -> str:
    if level <= 1:
        return "course"
    if level == 2:
        return "chapter"
    if level == 3:
        return "section"
    return "knowledge_point"


def _normalize_graph_payload(payload: dict, fallback_name: str) -> dict:
    """校验并规范化导入 JSON；节点/边引用统一用输入中的节点 id。"""
    meta = payload.get("graph") or {}
    if not isinstance(meta, dict):
        raise ValueError("graph 必须是 JSON 对象")
    graph_type = str(meta.get("type") or "knowledge").strip()
    if graph_type not in GRAPH_TYPES:
        raise ValueError(f"不支持的图谱类型: {graph_type}")
    name = str(meta.get("name") or fallback_name or "知识图谱").strip()[:200] or "知识图谱"
    source = str(meta.get("source") or "").strip()[:200]
    source_url = str(meta.get("source_url") or "").strip()[:500]

    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("nodes 不能为空")
    if len(raw_nodes) > MAX_GRAPH_NODES:
        raise ValueError(f"节点数超过上限（{MAX_GRAPH_NODES}）")
    raw_edges = payload.get("edges") or []
    if not isinstance(raw_edges, list):
        raise ValueError("edges 必须是数组")
    if len(raw_edges) > MAX_GRAPH_EDGES:
        raise ValueError(f"边数超过上限（{MAX_GRAPH_EDGES}）")

    nodes = []
    seen_ids = set()
    for index, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index + 1} 个节点格式错误")
        external_id = raw.get("id")
        if external_id is None:
            external_id = raw.get("external_id")
        if not isinstance(external_id, (str, int)) or not str(external_id).strip():
            raise ValueError(f"第 {index + 1} 个节点缺少 id")
        external_id = str(external_id).strip()
        if external_id in seen_ids:
            raise ValueError(f"节点 id 重复: {external_id}")
        seen_ids.add(external_id)

        node_name = raw.get("name")
        if not isinstance(node_name, str) or not node_name.strip():
            raise ValueError(f"节点 {external_id} 缺少名称")
        node_name = node_name.strip()[:200]

        parent = raw.get("parent_id")
        if parent is None:
            parent = raw.get("parent_external_id")
        if parent in (None, "", 0, "0"):
            parent = None
        else:
            parent = str(parent).strip()

        description = raw.get("description") or ""
        if not isinstance(description, str):
            description = str(description)
        description = description.strip()[:2000]

        node_type = raw.get("type") or raw.get("node_type") or ""
        node_type = str(node_type).strip()[:50]

        try:
            level = int(raw.get("level") or 0)
        except (TypeError, ValueError):
            level = 0

        try:
            sort_order = int(raw.get("sort_order")) if raw.get("sort_order") is not None else index
        except (TypeError, ValueError):
            sort_order = index

        metadata = raw.get("metadata")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise ValueError(f"节点 {external_id} 的 metadata 必须是对象")
        try:
            meta_size = len(json.dumps(metadata, ensure_ascii=False).encode())
        except (TypeError, ValueError):
            raise ValueError(f"节点 {external_id} 的 metadata 包含不可序列化的值")
        if meta_size > MAX_NODE_METADATA_BYTES:
            raise ValueError(f"节点 {external_id} 的 metadata 超过 10KB")

        nodes.append({
            "external_id": external_id,
            "parent_external_id": parent,
            "name": node_name,
            "level": level,
            "node_type": node_type,
            "description": description,
            "sort_order": sort_order,
            "metadata": metadata,
        })

    id_set = {node["external_id"] for node in nodes}
    for node in nodes:
        parent = node["parent_external_id"]
        if parent is None:
            continue
        if parent == node["external_id"]:
            raise ValueError(f"节点不能以自己为父节点: {node['external_id']}")
        if parent not in id_set:
            raise ValueError(f"节点 {node['external_id']} 的父节点不存在: {parent}")

    parent_map = {node["external_id"]: node["parent_external_id"] for node in nodes}
    state = {}
    for start in parent_map:
        if state.get(start) == 2:
            continue
        chain = []
        current = start
        while current and state.get(current) != 2:
            if state.get(current) == 1:
                raise ValueError(f"节点层级存在循环: {current}")
            state[current] = 1
            chain.append(current)
            current = parent_map.get(current)
        for node_id in chain:
            state[node_id] = 2

    depth_cache = {}
    for start in parent_map:
        if start in depth_cache:
            continue
        chain = []
        current = start
        while current and current not in depth_cache:
            chain.append(current)
            current = parent_map.get(current)
        depth = depth_cache.get(current, 0) if current else 0
        for node_id in reversed(chain):
            depth += 1
            depth_cache[node_id] = depth

    for node in nodes:
        if node["level"] <= 0:
            node["level"] = depth_cache.get(node["external_id"], 1)
        node["level"] = max(1, min(20, node["level"]))
        if not node["node_type"]:
            node["node_type"] = _infer_node_type(node["level"])

    edges = []
    seen_edges = set()
    for index, raw in enumerate(raw_edges):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index + 1} 条边格式错误")
        edge_source = raw.get("source", raw.get("source_id"))
        edge_target = raw.get("target", raw.get("target_id"))
        if edge_source is None or edge_target is None:
            raise ValueError(f"第 {index + 1} 条边缺少 source/target")
        edge_source, edge_target = str(edge_source).strip(), str(edge_target).strip()
        if edge_source not in id_set or edge_target not in id_set:
            raise ValueError(f"第 {index + 1} 条边引用了不存在的节点")
        if edge_source == edge_target:
            raise ValueError(f"第 {index + 1} 条边不能自环")
        relation = str(raw.get("relation") or "related").strip()[:50] or "related"
        try:
            weight = float(raw.get("weight", 1))
        except (TypeError, ValueError):
            raise ValueError(f"第 {index + 1} 条边 weight 必须是数字")
        metadata = raw.get("metadata")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise ValueError(f"第 {index + 1} 条边 metadata 必须是对象")
        try:
            meta_size = len(json.dumps(metadata, ensure_ascii=False).encode())
        except (TypeError, ValueError):
            raise ValueError(f"第 {index + 1} 条边 metadata 包含不可序列化的值")
        if meta_size > MAX_EDGE_METADATA_BYTES:
            raise ValueError(f"第 {index + 1} 条边 metadata 超过 5KB")
        key = (edge_source, edge_target, relation)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        edges.append({
            "source": edge_source,
            "target": edge_target,
            "relation": relation,
            "weight": weight,
            "metadata": metadata,
        })

    return {
        "graph_type": graph_type,
        "name": name,
        "source": source,
        "source_url": source_url,
        "nodes": nodes,
        "edges": edges,
    }


def _parse_course_payload(data: dict, partial: bool = False):
    """校验课程名称/描述，返回 (fields, error)。"""
    fields = {}
    if not partial or "name" in data:
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            return None, "课程名称不能为空"
        name = name.strip()
        if len(name) > 100:
            return None, "课程名称不能超过 100 个字符"
        fields["name"] = name
    if not partial or "description" in data:
        description = data.get("description", "")
        if description is None:
            description = ""
        if not isinstance(description, str):
            return None, "课程描述必须是字符串"
        description = description.strip()
        if len(description) > 500:
            return None, "课程描述不能超过 500 个字符"
        fields["description"] = description
    return fields, None


def create_app(config: Config = None) -> Flask:
    config = config or Config()
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = config.max_upload_mb * 1024 * 1024
    app.config["APP_CONFIG"] = config
    CORS(app, origins=config.cors_origins)

    logging.basicConfig(
        level=logging.DEBUG if config.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    store = JobStore(config.database_path)
    providers = build_providers(config)
    manager = JobManager(config, store, providers)
    manager.recover()
    app.extensions["store"] = store
    app.extensions["manager"] = manager

    # ---- 错误处理 ----

    @app.errorhandler(413)
    def too_large(_):
        return jsonify({"error": f"文件超过上传限制（{config.max_upload_mb}MB）"}), 413

    @app.errorhandler(404)
    def not_found(e):
        if request.path.startswith("/api/"):
            return jsonify({"error": "接口不存在"}), 404
        return e

    # ---- 配置 ----

    @app.get("/api/config")
    def api_config():
        return jsonify({
            "max_upload_mb": config.max_upload_mb,
            "providers": provider_info(config),
            "ai": {
                "configured": config.ai_configured,
                "provider": config.ai_provider or "openai-compatible",
                "model": config.ai_model,
            },
        })

    @app.get("/api/health")
    def api_health():
        return jsonify({"ok": True})

    # ---- 课程 ----

    @app.get("/api/courses")
    def list_courses():
        return jsonify([_course_public(c) for c in store.list_courses()])

    @app.post("/api/courses")
    def create_course():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "请求体必须是 JSON 对象"}), 400
        fields, error = _parse_course_payload(data)
        if error:
            return jsonify({"error": error}), 400
        course = store.create_course(fields["name"], fields.get("description", ""))
        return jsonify(_course_public(store.get_course_with_stats(course["id"]))), 201

    @app.get("/api/courses/<course_id>")
    def get_course(course_id):
        course = store.get_course_with_stats(course_id)
        if course is None:
            return jsonify({"error": "课程不存在"}), 404
        payload = _course_public(course)
        payload["graph"] = _graph_summary_public(store.get_graph_summary(course_id))
        return jsonify(payload)

    @app.patch("/api/courses/<course_id>")
    def update_course(course_id):
        if store.get_course(course_id) is None:
            return jsonify({"error": "课程不存在"}), 404
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "请求体必须是 JSON 对象"}), 400
        fields, error = _parse_course_payload(data, partial=True)
        if error:
            return jsonify({"error": error}), 400
        if not fields:
            return jsonify({"error": "没有可更新的字段"}), 400
        store.update_course(course_id, **fields)
        return jsonify(_course_public(store.get_course_with_stats(course_id)))

    @app.delete("/api/courses/<course_id>")
    def delete_course(course_id):
        if store.get_course(course_id) is None:
            return jsonify({"error": "课程不存在"}), 404
        active = store.course_active_count(course_id)
        if active:
            return jsonify(
                {"error": f"课程中还有 {active} 个视频正在处理，请等待完成后再删除"}
            ), 409
        job_ids = store.course_job_ids(course_id)
        for job_id in job_ids:
            manager.delete_job(job_id)
        store.delete_course(course_id)
        return jsonify({"ok": True, "deleted_videos": len(job_ids)})

    # ---- 知识图谱 ----

    @app.get("/api/courses/<course_id>/graph")
    def get_course_graph(course_id):
        if store.get_course(course_id) is None:
            return jsonify({"error": "课程不存在"}), 404
        data = store.get_graph_data(course_id)
        if data is None:
            return jsonify({"error": "课程还没有知识图谱"}), 404
        data["graph"] = _graph_summary_public(data["graph"])
        return jsonify(data)

    @app.post("/api/courses/<course_id>/graph/import")
    def import_course_graph(course_id):
        course = store.get_course(course_id)
        if course is None:
            return jsonify({"error": "课程不存在"}), 404
        if request.content_length and request.content_length > MAX_GRAPH_JSON_BYTES:
            return jsonify({"error": "知识图谱 JSON 超过 20MB 限制"}), 413
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "请提交 JSON 对象"}), 400
        try:
            normalized = _normalize_graph_payload(payload, course["name"])
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        store.replace_graph(course_id, **normalized)
        summary = store.get_graph_summary(course_id, normalized["graph_type"])
        return jsonify({
            "ok": True,
            "graph": _graph_summary_public(summary),
            "nodes": len(normalized["nodes"]),
            "edges": len(normalized["edges"]),
        }), 201

    @app.get("/api/courses/<course_id>/graph/nodes/<path:external_id>/links")
    def list_node_links(course_id, external_id):
        graph = store.get_graph(course_id)
        if graph is None:
            return jsonify({"error": "课程还没有知识图谱"}), 404
        if store.get_graph_node(graph["id"], external_id) is None:
            return jsonify({"error": "知识点不存在"}), 404
        return jsonify({"links": store.list_node_links(graph["id"], external_id)})

    @app.post("/api/courses/<course_id>/graph/nodes/<path:external_id>/links")
    def create_node_link(course_id, external_id):
        graph = store.get_graph(course_id)
        if graph is None:
            return jsonify({"error": "课程还没有知识图谱"}), 404
        if store.get_graph_node(graph["id"], external_id) is None:
            return jsonify({"error": "知识点不存在"}), 404

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "请求体必须是 JSON 对象"}), 400
        job_id = str(data.get("job_id") or "").strip()
        if not job_id:
            return jsonify({"error": "请选择视频"}), 400
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "视频不存在"}), 404
        if job.get("course_id") != course_id:
            return jsonify({"error": "视频不属于该课程"}), 400
        if job["status"] != "completed" or not job.get("result"):
            return jsonify({"error": "视频转写尚未完成"}), 400
        try:
            segment_id = int(data.get("segment_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "请选择文字稿片段"}), 400

        result = json.loads(job["result"] or "{}")
        segments = result.get("segments") or []
        if segment_id < 0 or segment_id >= len(segments):
            return jsonify({"error": "文字稿片段不存在"}), 400
        segment = segments[segment_id]
        try:
            start_time = float(segment.get("start") or 0)
            end_time = float(segment.get("end") or 0)
        except (TypeError, ValueError):
            return jsonify({"error": "文字稿片段时间无效"}), 400

        link = store.create_node_link(
            graph["id"], external_id, job_id, segment_id,
            start_time, end_time, segment.get("text") or "",
        )
        if link is None:
            return jsonify({"error": "关联创建失败"}), 500
        return jsonify(store.get_node_link(link["id"])), 201

    @app.delete("/api/courses/<course_id>/graph/nodes/<path:external_id>/links/<link_id>")
    def delete_node_link(course_id, external_id, link_id):
        graph = store.get_graph(course_id)
        if graph is None:
            return jsonify({"error": "课程还没有知识图谱"}), 404
        if not store.delete_node_link(graph["id"], external_id, link_id):
            return jsonify({"error": "关联不存在"}), 404
        return jsonify({"ok": True})

    @app.post("/api/transcriptions/<job_id>/auto-link")
    def auto_link_transcription(job_id):
        """调用已配置的 OpenAI Compatible / DeepSeek 服务自动对齐知识点。"""
        if not config.ai_configured:
            return jsonify({
                "error": "AI 服务未配置。请在 backend/.env 设置 AI_PROVIDER / AI_API_KEY / AI_MODEL"
            }), 503
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "视频不存在"}), 404
        if job["status"] != "completed" or not job.get("result"):
            return jsonify({"error": "视频转写尚未完成"}), 400
        course_id = job.get("course_id")
        course = store.get_course(course_id) if course_id else None
        if course is None:
            return jsonify({"error": "视频没有关联课程"}), 400
        graph = store.get_graph(course_id)
        if graph is None:
            return jsonify({"error": "课程还没有知识图谱"}), 400
        graph_data = store.get_graph_data(course_id)
        if not graph_data:
            return jsonify({"error": "课程知识图谱为空"}), 400

        result = json.loads(job["result"] or "{}")
        segments = result.get("segments") or []
        if not segments:
            return jsonify({"error": "视频没有文字稿片段"}), 400

        try:
            ai_result = match_knowledge_points(
                config, course["name"], job["original_name"],
                graph_data["nodes"], segments,
            )
        except AIMatcherError as exc:
            return jsonify({"error": str(exc)}), 502

        nodes_by_external = {node["external_id"]: node for node in graph_data["nodes"]}
        segments_by_id = {segment["id"]: segment for segment in segments}
        valid_links = []
        seen = set()
        matched_nodes = set()
        for match in ai_result.get("matches") or []:
            if not isinstance(match, dict):
                continue
            node_id = str(match.get("node_id") or "").strip()
            if node_id not in nodes_by_external:
                continue
            segment_ids = match.get("segment_ids")
            if not isinstance(segment_ids, list):
                continue
            try:
                confidence = float(match.get("confidence"))
            except (TypeError, ValueError):
                confidence = None
            if confidence is not None:
                confidence = max(0.0, min(1.0, confidence))
            node_count = 0
            for raw_segment_id in segment_ids:
                try:
                    segment_id = int(raw_segment_id)
                except (TypeError, ValueError):
                    continue
                segment = segments_by_id.get(segment_id)
                if segment is None:
                    continue
                key = (node_id, segment_id)
                if key in seen:
                    continue
                seen.add(key)
                valid_links.append({
                    "node_external_id": node_id,
                    "segment_id": segment_id,
                    "start_time": float(segment.get("start") or 0),
                    "end_time": float(segment.get("end") or 0),
                    "text": segment.get("text") or "",
                    "confidence": confidence,
                })
                matched_nodes.add(node_id)
                node_count += 1
                if node_count >= 5:
                    break

        if not valid_links:
            return jsonify({
                "ok": True,
                "matched_nodes": 0,
                "links": 0,
                "candidates": 0,
                "model": ai_result.get("model"),
                "message": "AI 没有找到可用的匹配，原有自动关联已保留",
            })

        inserted = store.replace_auto_links(job_id, graph["id"], valid_links)
        return jsonify({
            "ok": True,
            "matched_nodes": len(matched_nodes),
            "links": inserted,
            "candidates": len(valid_links),
            "model": ai_result.get("model"),
            "usage": ai_result.get("usage") or {},
        })

    # ---- 任务 ----

    @app.post("/api/transcriptions")
    def create_transcription():
        file = request.files.get("file")
        if file is None or not file.filename:
            return jsonify({"error": "请选择要上传的视频文件"}), 400
        provider_id = (request.form.get("provider") or "").strip()
        if provider_id not in providers:
            return jsonify({"error": f"转写服务商不可用: {provider_id}（请检查密钥配置）"}), 400
        course_id = (request.form.get("course_id") or "").strip()
        if not course_id:
            return jsonify({"error": "请选择课程"}), 400
        if store.get_course(course_id) is None:
            return jsonify({"error": "课程不存在"}), 400

        options = {}
        raw_options = request.form.get("options")
        if raw_options:
            try:
                options = json.loads(raw_options)
            except json.JSONDecodeError:
                return jsonify({"error": "options 参数不是合法 JSON"}), 400
            if not isinstance(options, dict):
                return jsonify({"error": "options 必须是 JSON 对象"}), 400

        original_name = Path(file.filename).name
        ext = Path(original_name).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTS:
            return jsonify({"error": f"不支持的视频格式: {ext or '无扩展名'}"}), 400

        job_id = uuid.uuid4().hex
        job_dir = config.job_dir(job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        video_filename = f"source{ext}"
        video_path = job_dir / video_filename
        file.save(video_path)

        try:
            meta = media.probe(video_path)
            if not meta["has_audio"]:
                raise media.MediaError("视频中没有音轨")
        except media.MediaError as e:
            shutil.rmtree(job_dir, ignore_errors=True)
            return jsonify({"error": f"无法读取视频文件: {e}"}), 400

        job = store.create(
            id=job_id,
            course_id=course_id,
            original_name=original_name,
            provider=provider_id,
            options=json.dumps(options, ensure_ascii=False),
            video_filename=video_filename,
            audio_filename="audio.wav",
            duration=round(meta["duration"], 2) if meta["duration"] else None,
        )
        manager.submit(job_id)
        return jsonify(_public(job)), 202

    @app.get("/api/transcriptions")
    def list_transcriptions():
        try:
            limit = max(1, min(200, int(request.args.get("limit", 50))))
        except ValueError:
            limit = 50
        course_id = request.args.get("course_id") or None
        return jsonify([_public(j) for j in store.list(limit=limit, course_id=course_id)])

    @app.get("/api/transcriptions/<job_id>")
    def get_transcription(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        return jsonify(_public(job))

    @app.get("/api/transcriptions/<job_id>/result")
    def get_result(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        if job["status"] != "completed":
            return jsonify({"error": f"转写尚未完成（当前状态: {job['status']}）"}), 409
        result = json.loads(job["result"] or "{}")
        result["id"] = job_id
        result["count"] = len(result.get("segments") or [])
        return jsonify(result)

    @app.get("/api/transcriptions/<job_id>/export")
    def export_transcription(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        if job["status"] != "completed":
            return jsonify({"error": "转写尚未完成"}), 409
        fmt = request.args.get("format", "srt").lower()
        if fmt not in EXPORT_FORMATS:
            return jsonify({"error": f"不支持的导出格式: {fmt}"}), 400
        result = json.loads(job["result"] or "{}")
        content = EXPORT_FORMATS[fmt](result.get("segments") or [])
        stem = (Path(job["original_name"]).stem or "transcript")
        stem = stem.replace("\r", "").replace("\n", "")[:100]
        # HTTP 头只能是 latin-1；中文文件名用 RFC 5987 的 filename* 传递
        ascii_stem = "".join(
            c if c.isascii() and (c.isalnum() or c in "-_") else "_" for c in stem
        ).strip("_") or "transcript"
        encoded_name = quote(f"{stem}.{fmt}")
        resp = app.response_class(content, mimetype="text/plain")
        resp.headers["Content-Disposition"] = (
            f"attachment; filename=\"{ascii_stem}.{fmt}\"; "
            f"filename*=UTF-8''{encoded_name}"
        )
        return resp

    @app.get("/api/transcriptions/<job_id>/video")
    def get_video(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        video_path = config.job_dir(job_id) / job["video_filename"]
        if not video_path.is_file():
            return jsonify({"error": "视频文件不存在"}), 404
        mimetype = mimetypes.guess_type(job["video_filename"])[0] or "application/octet-stream"
        # conditional=True 支持 Range 请求，前端 video 标签拖动进度条依赖它
        return send_file(video_path, mimetype=mimetype, conditional=True)

    @app.get("/api/transcriptions/<job_id>/move-preview")
    def move_preview(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        target_id = (request.args.get("course_id") or "").strip()
        if not target_id:
            return jsonify({"error": "请选择目标课程"}), 400
        if store.get_course(target_id) is None:
            return jsonify({"error": "目标课程不存在"}), 404
        links = store.list_job_links(job_id)
        target_graph = store.get_graph(target_id)
        matched = 0
        if target_graph is not None:
            target_ids = store.graph_node_external_ids(target_graph["id"])
            matched = sum(
                1 for link in links if link["node_external_id"] in target_ids
            )
        return jsonify({
            "links_total": len(links),
            "links_matched": matched,
            "links_unmatched": len(links) - matched,
            "target_has_graph": target_graph is not None,
            "target_graph": (
                _graph_summary_public(store.get_graph_summary(target_id))
                if target_graph else None
            ),
        })

    @app.patch("/api/transcriptions/<job_id>")
    def update_transcription(job_id):
        """移动视频到其他课程，并按策略处理知识点关联。"""
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "请求体必须是 JSON 对象"}), 400
        course_id = data.get("course_id")
        if not isinstance(course_id, str) or not course_id.strip():
            return jsonify({"error": "请选择目标课程"}), 400
        course_id = course_id.strip()
        if store.get_course(course_id) is None:
            return jsonify({"error": "目标课程不存在"}), 400
        link_policy = str(data.get("link_policy") or "keep").strip().lower()
        if link_policy not in ("keep", "move", "drop"):
            return jsonify({"error": "link_policy 必须是 keep / move / drop"}), 400

        target_graph = None
        if link_policy == "move":
            target_graph = store.get_graph(course_id)
            if target_graph is None:
                return jsonify({"error": "目标课程还没有知识图谱，无法迁移关联"}), 400

        stats = store.move_job_with_links(
            job_id, course_id, link_policy,
            target_graph["id"] if target_graph else None,
        )
        payload = _public(store.get(job_id))
        payload.update({"link_policy": link_policy, **stats})
        return jsonify(payload)

    @app.post("/api/transcriptions/<job_id>/retry")
    def retry_transcription(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "任务不存在"}), 404
        if job["status"] in ("pending", "extracting", "transcribing"):
            return jsonify({"error": "任务正在处理中，无法重试"}), 409
        if job["status"] == "completed":
            return jsonify({"error": "任务已完成，无需重试"}), 409
        if job["provider"] not in providers:
            return jsonify({"error": "原转写服务商当前不可用，请检查密钥配置"}), 400
        video_path = config.job_dir(job_id) / job["video_filename"]
        if not video_path.is_file():
            return jsonify({"error": "原始视频文件已丢失，请重新上传"}), 400

        store.update(
            job_id, status="pending", progress=0, message="排队中",
            error=None, result=None,
        )
        manager.submit(job_id)
        return jsonify(_public(store.get(job_id))), 202

    @app.delete("/api/transcriptions/<job_id>")
    def delete_transcription(job_id):
        if store.get(job_id) is None:
            return jsonify({"error": "任务不存在"}), 404
        manager.delete_job(job_id)
        return jsonify({"ok": True})

    # ---- 前端静态文件（生产模式：npm run build 后由 Flask 直接托管） ----

    dist_dir = config.project_dir / "frontend" / "dist"
    if dist_dir.is_dir():
        @app.route("/", defaults={"path": ""})
        @app.route("/<path:path>")
        def spa(path):
            if path.startswith("api/"):
                return jsonify({"error": "接口不存在"}), 404
            target = safe_join(str(dist_dir), path)
            if target and Path(target).is_file():
                return send_file(target)
            return send_from_directory(dist_dir, "index.html")

    return app


if __name__ == "__main__":
    _config = Config()
    _app = create_app(_config)
    _app.run(host=_config.host, port=_config.port, debug=_config.debug, threaded=True)
