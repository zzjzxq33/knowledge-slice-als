# 知识切片 · 视频转文字（knowledge-slice-als）

创建课程 → 课程内上传视频 → 服务端用 ffmpeg 分离音轨 → 调用讯飞 / 腾讯云语音识别 → 生成带时间轴的文字稿。

- **后端**：Python + Flask（任务队列、SQLite 持久化、ffmpeg 封装）
- **前端**：Vue 3 + Vuetify 3（上传、进度轮询、视频播放联动时间轴、搜索、SRT/VTT/TXT 导出）

## 功能

- **课程化管理**：首页展示课程列表，每个课程可包含多个视频；支持新建、改名、删除课程
- 视频可在课程之间移动（课程视频列表或视频详情页均可操作），移动时可选择保留/迁移/清空知识点关联
- 删除课程会级联删除课程内视频与文字稿；有正在处理的任务时禁止删除
- **知识图谱**：导入 JSON 后在课程页可视化（横向/径向树、节点详情），支持从参考站点用脚本抓取
- **知识点 → 视频时间轴**：在节点详情关联课程文字稿片段，点击直接跳转到视频对应时间播放
- **AI 自动对齐**：视频页一键调用 DeepSeek / OpenAI Compatible，把知识点自动匹配到文字稿片段
- 课程内视频上传（MP4 / MOV / MKV / AVI / WEBM 等），上传上限可配置
- ffmpeg 自动提取音轨，统一转为 16kHz 单声道 PCM，并带进度回报
- 两种转写服务商可切换：
  - **讯飞开放平台 · 语音听写（流式版 WebSocket）**：长音频自动按静音点切成 ≤55s 小段逐段转写
  - **腾讯云 · 录音文件识别**：base64 直接提交（无需公网 URL），长音频按静音点切成 ≤280s 的 mp3 片（约 1.2MB/片，低于接口 5MB 限制）逐片转写，支持词级时间戳与说话人分离
  - **模拟转写（开发调试）**：无需任何密钥即可跑通全流程
- 带时间轴的文字稿：点击任意一句跳转视频对应位置，播放时高亮并自动跟随
- 全文搜索、复制全部文字稿、导出 SRT / VTT / 纯文本
- 深浅色主题

## 环境要求

- Python 3.10+，Node 18+，ffmpeg（`ffmpeg`、`ffprobe` 在 PATH 中）

## 快速开始

### 1. 后端

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # 按需填写密钥（见下方配置说明）
.venv/bin/python app.py       # 默认 http://127.0.0.1:5000
```

### 2. 前端

开发模式（Vite 热更新，/api 自动代理到 5000 端口）：

```bash
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

生产模式（构建后由 Flask 直接托管，只启动后端即可）：

```bash
cd frontend && npm run build
# 然后访问 http://127.0.0.1:5000
```

## 配置（backend/.env）

### 讯飞开放平台

1. 注册 [讯飞开放平台](https://console.xfyun.cn/)，创建应用
2. 开通「语音听写（流式版）」服务
3. 在应用详情中获取 `APPID` / `APIKey` / `APISecret` 填入：

```ini
XFYUN_APP_ID=你的APPID
XFYUN_API_KEY=你的APIKey
XFYUN_API_SECRET=你的APISecret
```

可选调优：

- `XFYUN_CHUNK_SECONDS=55` — 每段音频上限（接口每会话约 60s）
- `XFYUN_FRAME_SLEEP=0.01` — 发帧间隔，约 4 倍速发送；调大更稳，`0` 为全速

### 腾讯云

1. [腾讯云](https://console.cloud.tencent.com/asr) 开通「录音文件识别」
2. 在 [API 密钥管理](https://console.cloud.tencent.com/cam/capi) 获取 `SecretId` / `SecretKey` 填入：

```ini
TENCENT_SECRET_ID=你的SecretId
TENCENT_SECRET_KEY=你的SecretKey
TENCENT_ENGINE=16k_zh        # 可选 16k_zh / 16k_zh_video / 16k_zh_large / 8k_zh
```

### AI 自动对齐（OpenAI Compatible / DeepSeek）

视频详情页的「AI 对齐知识点」按钮会把当前视频文字稿和课程知识点发送给 AI，
自动建立知识点 → 视频片段关联。支持三种配置：

```ini
# 1) DeepSeek
AI_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-...
AI_MODEL=deepseek-chat

# 2) OpenAI
AI_PROVIDER=openai
OPENAI_API_KEY=sk-...
AI_MODEL=gpt-4o-mini

# 3) 任意 OpenAI Compatible 服务（Ollama / vLLM / LM Studio / 自建网关）
AI_PROVIDER=openai-compatible
AI_BASE_URL=http://127.0.0.1:11434/v1
AI_MODEL=qwen2.5:7b
# AI_API_KEY=            # 本地服务可留空
```

通用项：

- `AI_JSON_MODE=1` — 使用 `response_format` 强制 JSON；不支持时自动降级重试
- `AI_TIMEOUT=180` — 单次请求读超时（秒）；推理模型建议 600
- `AI_MAX_TOKENS=8192` — 推理模型（如 `deepseek-flash` / `deepseek-reasoner`）建议 32768，避免推理 token 占满后没有最终 JSON
- `AI_MAX_INPUT_CHARS=120000` — 文字稿过长时提示，避免静默截断

注意：AI 分析会产生服务商费用；自动关联会替换该视频此前的 AI 关联，手动关联保留。
未配置 AI 时按钮仍可见，点击会提示配置方法。

### 开发调试

```ini
ENABLE_MOCK_PROVIDER=1        # 前端出现「模拟转写」选项，无需密钥
```

未配置任何密钥时，前端会上传区提示；配置完成后重启后端生效。

## 时间轴说明

| 服务商 | 时间戳来源 |
| --- | --- |
| 腾讯云 | 优先解析 `ResultDetail` 的句级 `StartMs` / `EndMs`（毫秒）+ 分片偏移；兼容 `Result` 的 JSON / 纯文本格式 |
| 讯飞语音听写 | 按静音点切分的小段内，按标点切句、按字数比例分摊时间 |
| 模拟转写 | 固定间隔生成的演示句 |

长音频切分优先落在**静音中点**（ffmpeg silencedetect），尽量避免切断句子；若整段没有静音，按固定上限硬切。

## API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/courses` | 课程列表（含视频数、总时长、任务状态统计） |
| POST | `/api/courses` | 新建课程（JSON：`name`、`description`） |
| GET | `/api/courses/<id>` | 课程详情与统计（含知识图谱摘要） |
| PATCH | `/api/courses/<id>` | 修改课程名称/描述 |
| DELETE | `/api/courses/<id>` | 删除课程及其视频（有进行中任务时返回 409） |
| GET | `/api/courses/<id>/graph` | 获取课程知识图谱（节点 + 关联边） |
| POST | `/api/courses/<id>/graph/import` | 导入/替换课程知识图谱（JSON） |
| GET | `/api/courses/<id>/graph/nodes/<external_id>/links` | 获取知识点关联的视频片段 |
| POST | `/api/courses/<id>/graph/nodes/<external_id>/links` | 关联视频片段（JSON：`job_id`、`segment_id`） |
| DELETE | `/api/courses/<id>/graph/nodes/<external_id>/links/<link_id>` | 取消关联 |
| POST | `/api/transcriptions/<id>/auto-link` | 调用 AI 自动匹配知识点与文字稿片段 |
| POST | `/api/transcriptions` | 上传视频创建转写任务（multipart：`file`、`provider`、`course_id`、`options` JSON） |
| GET | `/api/transcriptions` | 任务列表，可用 `?course_id=` 按课程过滤 |
| GET | `/api/transcriptions/<id>` | 任务状态与进度 |
| GET | `/api/transcriptions/<id>/result` | 带时间轴的文字稿 |
| GET | `/api/transcriptions/<id>/export?format=srt\|vtt\|txt` | 导出字幕 |
| GET | `/api/transcriptions/<id>/video` | 视频回放（支持 Range） |
| GET | `/api/transcriptions/<id>/move-preview?course_id=<target>` | 移动前关联统计（总数/可迁移/无法匹配） |
| PATCH | `/api/transcriptions/<id>` | 移动视频到其他课程（JSON：`course_id`、`link_policy=keep\|move\|drop`） |
| POST | `/api/transcriptions/<id>/retry` | 失败任务重试（复用已上传视频，无需重新上传） |
| DELETE | `/api/transcriptions/<id>` | 删除任务及文件 |
| GET | `/api/config` | 服务商可用性、上传限制等 |

腾讯云 `options` 示例：`{"engine": "16k_zh", "speaker_diarization": true}`

## 知识图谱

### 导入格式

课程页点击「导入 JSON」，选择图谱文件即可。示例见
[`examples/knowledge-graph.sample.json`](examples/knowledge-graph.sample.json)：

```json
{
  "version": 1,
  "graph": { "type": "knowledge", "name": "线性代数与几何", "source": "icourse.bupt.edu.cn" },
  "nodes": [
    { "id": "root", "parent_id": null, "name": "课程", "type": "course", "level": 1 },
    { "id": "p1", "parent_id": "root", "name": "行列式", "type": "chapter", "level": 2 }
  ],
  "edges": [
    { "source": "p1", "target": "root", "relation": "related", "weight": 1 }
  ]
}
```

- 节点通过 `parent_id` 表达层级；`edges` 用于跨层级关联边。
- `level` 缺省时按父子深度计算；`type` 缺省时按层级推断
  （1=课程、2=章、3=节、≥4=知识点）。
- 重新导入会整体替换该课程的知识图谱。

### 从参考站点爬取

参考站点（如 BUPT 自适应学习中心）的图谱数据在页面 SVG 的 `__data__` 中，
“导出”按钮只导出 JPEG。使用 [`tools/scrape_knowledge_graph.js`](tools/scrape_knowledge_graph.js)：

1. 打开知识图谱页面 → DevTools Console；
2. 粘贴脚本内容并回车，下载 JSON；
3. 在课程页导入该 JSON。

也提供基于 Chrome DevTools Protocol 的自动化脚本：
`tools/scrape-knowledge-graph-cdp.mjs`，详见 [`tools/README.md`](tools/README.md)。

### 知识点跳转视频

在课程图谱页点击任意知识点 → 右侧「关联」→ 选择视频和文字稿片段 → 关联；
之后点击节点详情中的片段即可跳转到视频对应时间播放（URL 形如 `/jobs/<id>?t=12.50`）。

也可以在视频详情页点击「AI 对齐知识点」，由已配置的 AI 自动完成批量关联。
AI 关联会标记 `AI` 来源和置信度，可像手动关联一样删除或点击跳转。

关联关系保存在 `node_segments` 表：以图谱 + 节点 `external_id` 为稳定键，
重新导入同一份图谱不会丢失；删除视频或课程会自动清理相关关联。

### 移动视频时的关联策略

移动弹窗会先统计该视频的知识点关联，并提供三种策略：

- **保留在原课程图谱**（`keep`）：视频移动，关联仍属于原课程；
- **迁移到目标课程图谱**（`move`）：目标图谱存在相同 `external_id` 的节点时迁移，
  无法匹配的关联会被删除；目标课程没有图谱时不可选；
- **清空该视频的所有关联**（`drop`）：删除全部知识点关联。

预览接口：`GET /api/transcriptions/<id>/move-preview?course_id=<target>`，
返回 `links_total`、`links_matched`、`links_unmatched`、`target_has_graph`。
移动操作在同一个数据库事务内完成视频归属和关联变更。

## 测试

```bash
cd backend
.venv/bin/python -m unittest discover -s tests -v
```

覆盖：课程 CRUD/统计/级联删除、旧库自动迁移、知识图谱导入/替换/校验、知识点关联视频片段、移动视频时的 keep/move/drop 关联策略、AI 自动对齐（AI 调用 mock）、任务全流程（模拟转写）、上传校验、无音轨视频拒绝、SRT/VTT/TXT 导出、视频 Range 请求、静音检测、分片规划、切句。

## 目录结构

```
backend/
  app.py              Flask 入口与 API 路由
  ai_matcher.py       OpenAI Compatible / DeepSeek 知识点匹配
  config.py           环境变量配置
  db.py               SQLite 课程 / 任务存储与旧数据迁移
  jobs.py             后台任务：抽音轨 -> 转写 -> 生成文字稿
  media.py            ffmpeg 封装：探测 / 抽音轨 / 静音检测 / 切分
  utils.py            切句、时间格式、字幕导出
  providers/          转写服务商（xfyun / tencent / mock，统一接口）
  tests/              unittest 测试
  storage/            上传视频、音轨、数据库（自动生成）
frontend/
  src/views/HomeView.vue            课程列表
  src/views/CourseView.vue          课程详情：上传面板 + 视频列表 + 知识图谱入口
  src/views/CourseGraphView.vue     知识图谱可视化
  src/views/JobView.vue             播放器 + 时间轴文字稿联动
  src/components/CourseList.vue        课程卡片
  src/components/CourseFormDialog.vue  新建/编辑课程弹窗
  src/components/MoveVideoDialog.vue   移动视频到其他课程
  src/components/ImportGraphDialog.vue 导入知识图谱 JSON
  src/components/LinkSegmentDialog.vue 关联知识点与视频片段
tools/
  scrape_knowledge_graph.js            DevTools Console 抓取脚本
  scrape-knowledge-graph-cdp.mjs       CDP 自动化抓取脚本
examples/
  knowledge-graph.sample.json          知识图谱导入示例
```

## 常见问题

- **浏览器放不了 MKV / HEVC 视频**：文字稿与时间轴不受影响，页面会提示可本地播放对照。
- **上传超时 / 文件过大**：调大 `MAX_UPLOAD_MB`；如经 nginx 反代需同步调大 `client_max_body_size`。
- **旧数据**：升级后原有视频会自动归入「未分类课程」，可直接重命名该课程，或把视频移动到新课程。
- **服务重启后任务中断**：重启时后端会自动把未完成任务重新排队。
- **删除课程**：课程内视频与文字稿会被一并删除；若有视频正在处理，需等待完成后再删除。
- **任务失败**：在任务详情页点击「重新转写」，会复用已上传的视频重新执行，无需再次上传。
- **讯飞转写速度**：IAT 按帧间隔发送音频，`XFYUN_FRAME_SLEEP` 越小越快，过快可能被服务端限流，请按账号配额调整。
