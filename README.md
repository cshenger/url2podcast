# URL 转播客 Agent

<p align="center">
  <img src="images/logo.png" alt="URL 转播客 Agent Logo" width="160" />
</p>

输入一个网页地址或本地文稿，自动生成一段「主持人 + 嘉宾」的双人对话播客：抓取并清洗正文 → LLM 生成对话脚本 → 分角色 TTS 合成 → FFmpeg 拼接为单条 MP3 → 生成封面 → 在拟物收音机界面里播放、看逐句文稿。

![产品界面](images/product.png)

## 功能特性

- 支持网页 URL 与本地 PDF / Markdown / TXT 文稿两种素材来源；
- 主持人、嘉宾使用不同音色，逐句合成后按对话时序拼接，片段之间留静音间隔；
- 「扩展讨论」开关：开启后 LLM 可通过内置 Tavily MCP 工具联网补充背景资料；
- 主模型 + 备用模型自动切换；文生图同样支持主备服务；
- 封面、文稿、搜索记录、音频路径统一存入 SQLite，任务自动保留 7 天并在启动时清理过期记录；
- 前端收音机界面：预设台列表、播放进度刻度、音量旋钮、逐句文稿高亮跳转、任务状态轮询。

## 技术栈

### 后端

| 类别 | 选型 |
| --- | --- |
| 语言 | Python 3.11+（开发验证版本 3.12） |
| Web 框架 | FastAPI + Uvicorn |
| 流程编排 | LangGraph + langgraph-checkpoint-sqlite（支持断点状态保存） |
| 存储 | SQLite（业务库 + LangGraph Checkpointer） |
| TTS | edge-tts |
| 音频处理 | 本地 FFmpeg / ffprobe（负责校验、重采样与拼接） |
| 联网搜索 | FastMCP 内置 stdio 服务 + Tavily `web_search` 工具 |
| 外部 API | `httpx` 调用 OpenAI 兼容的 Chat Completions 与 Images Generations 接口 |

### 前端

| 类别 | 选型 |
| --- | --- |
| 语言 | TypeScript |
| 框架 | React 19 |
| 构建 | Vite 8 |
| 样式 | Tailwind CSS 4 |
| 组件 | shadcn/ui（基于 Radix UI）、lucide-react 图标 |
| 代码检查 | oxlint |

## 环境支持

- **操作系统**：Windows 10/11 已验证。Linux、macOS 也可运行，但需要把 `.env` 中的 `FFMPEG_BIN_PATH` 改成对应平台的路径；前端 `npm run start` 一键脚本使用 Windows 的 `.venv\Scripts\python.exe`，其他平台请按下方说明分别启动前后端。
- **Python**：3.11 或更高版本（用到了 `asyncio.timeout`，开发验证为 3.12）。
- **Node.js**：Vite 8 要求 Node.js 20.19+ 或 22.12+（开发验证为 v24）。
- **FFmpeg**：必须本机安装，且 `ffmpeg.exe` 与 `ffprobe.exe` 可用；程序不会在 `PATH` 里自动搜索，必须显式配置路径。
- **网络**：需要能访问所填写的 LLM、文生图、Tavily 以及 edge-tts 服务。

## 快速开始

### 1. 克隆项目

```bash
git clone https://github.com/cshenger/url2podcast.git
cd url2podcast
```

### 2. 准备配置文件

仓库里只提供不含密钥的模板，复制后填写自己的密钥：

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
```

```bash
# macOS / Linux
cp .env.example .env
```

`.env` 已在 `.gitignore` 中，永远不要提交它。详见下面的「配置项说明」。

### 3. 安装 Python 依赖

```powershell
# Windows
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```bash
# macOS / Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 4. 配置 FFmpeg

下载并安装 FFmpeg（Windows 可用 gyan.dev 或 BtbN 的构建包），然后在 `.env` 里填写路径，两种写法都可以：

```dotenv
# 指向 bin 目录（程序会自动找目录下的 ffmpeg / ffprobe）
FFMPEG_BIN_PATH=D:\Program Files\ffmpeg-master-latest-win64-gpl-shared\bin

# 或者直接指向可执行文件
# FFMPEG_BIN_PATH=D:\Program Files\ffmpeg\bin\ffmpeg.exe
```

可读的 ffmpeg 与 ffprobe 缺一不可；启动时会执行 `ffmpeg -version` 做探测，失败会直接报错。

### 5. 安装前端依赖

```bash
cd frontend
npm install
```

### 6. 启动

Windows 上一键同时启动前后端：

```powershell
cd frontend
npm run start
```

或者分别启动（Linux/macOS 请用这种方式）：

```bash
# 终端 1：后端，监听 8000
python main.py serve --host 127.0.0.1 --port 8000

# 终端 2：前端，监听 5173
cd frontend && npm run dev
```

浏览器打开 <http://127.0.0.1:5173>。前端开发服务器会把 `/api` 请求代理到 `http://127.0.0.1:8000`，所以浏览器端不需要配置跨域。`Ctrl+C` 可停止进程。

## 配置项说明

所有配置都在项目根目录的 `.env` 中，完整字段见 `.env.example`。

### LLM（对话脚本与封面提示词）

```dotenv
LLM_BASE_URL=https://api.agnes-ai.cn/v1/chat/completions
LLM_API_KEY=你的密钥
LLM_MODEL_NAME=agnes-3.0-flash
LLM_TIMEOUT_SECONDS=75
```

`LLM_BASE_URL` 既可以填完整的 `/chat/completions` 地址，也可以只填 `https://域名/v1`；程序会自动补上 `/chat/completions`。

### 备用 LLM

```dotenv
LLM_FALLBACK_BASE_URL=https://token.sensenova.cn/v1
LLM_FALLBACK_API_KEY=你的密钥
LLM_FALLBACK_MODEL_NAME=sensenova-6.8-flash-lite
LLM_FALLBACK_TIMEOUT_SECONDS=90
```

主模型超时、限流、返回格式异常时会自动切到备用模型；内容校验重试时也会优先用备用模型。把这几个字段留空即可禁用备用模型。

### Tavily 联网搜索（MCP）

```dotenv
MCP_CONNECTION_TYPE=stdio
MCP_SERVER_ENDPOINT=
TAVILY_API_KEY=你的密钥
```

默认 `stdio`：程序自动以 `python -m mcp_server.tavily_mcp_server` 启动内置 FastMCP 服务，密钥从 `.env` 读取。若改为 `sse`，需要自行启动 MCP 服务并填写 `MCP_SERVER_ENDPOINT`。只有打开前端「扩展讨论」开关时才会调用搜索。

### 文生图（封面）

```dotenv
IMAGE_GEN_BASE_URL=https://api.siliconflow.cn/v1/images/generations
IMAGE_GEN_API_KEY=你的密钥
IMAGE_GEN_MODEL_NAME=Kwai-Kolors/Kolors
IMAGE_GEN_API_STYLE=siliconflow
IMAGE_SIZE=1024x1024

IMAGE_GEN_FALLBACK_BASE_URL=https://api.agnes-ai.cn/v1/images/generations
IMAGE_GEN_FALLBACK_API_KEY=你的密钥
IMAGE_GEN_FALLBACK_MODEL_NAME=agnes-image-2.5-flash
IMAGE_GEN_FALLBACK_API_STYLE=openai
```

主服务用 SiliconFlow 的 `Kwai-Kolors/Kolors`，备用服务用 Agnes 的 `agnes-image-2.5-flash`。生成的图片会被校验并统一处理为 512×512 的 PNG 封面；封面生成失败不会让整个任务失败。

### 音色与其他

```dotenv
VOICE_HOST=zh-CN-XiaoxiaoNeural
VOICE_GUEST=zh-CN-YunyangNeural
DB_PATH=./data/podcast_store.sqlite
CHECKPOINT_DB_PATH=./data/checkpoint.sqlite
OUTPUT_DIR=./output
RETENTION_DAYS=7
SEGMENT_SILENCE_SECONDS=0.3
```

主持人、嘉宾音色必须不同，且必须是 edge-tts 支持的音色名。前端可选音色定义在 `frontend/src/lib/voices.ts`，如果不改前端选项，请从这个文件里挑选。相对路径都基于项目根目录解析；`data/` 与 `output/` 会在首次运行时自动创建。

## 模型替换指南

项目当前使用 **agnes（文本）、Kwai-Kolors（文生图）、sensenova（备用文本）、agnes-image（备用文生图）**。这些名字只是 `.env` 里的配置值，换服务商通常不需要改代码。

### 替换文本模型（agnes / sensenova → 其他）

只要对方提供 OpenAI 兼容的 `/chat/completions` 接口且响应里包含 `choices[0].message.content`，改 3 个字段即可：

```dotenv
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=你的新密钥
LLM_MODEL_NAME=gpt-4o-mini
```

例如换成 DeepSeek：

```dotenv
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=你的新密钥
LLM_MODEL_NAME=deepseek-chat
```

备用模型同理，改 `LLM_FALLBACK_*` 三个字段；不需要备用就留空。相关代码在 `utils/llm_utils.py`，若服务商返回结构特殊（例如内容在 `output.text` 里），只需调整该文件对响应的解析。

### 替换文生图模型（Kwai-Kolors / agnes-image → 其他）

把 `IMAGE_GEN_*`（或 `IMAGE_GEN_FALLBACK_*`）的地址、密钥、模型名换掉，并选择与服务商匹配的 `IMAGE_GEN_API_STYLE`：

- `siliconflow`：请求体使用 `image_size` 与 `num_inference_steps`，响应取 `images[0]` 中的 `url` 或 `b64_json`（硅基流动风格）；
- `openai`：请求体使用 `n`、`size`、`response_format=b64_json`，响应取 `data[0]`（OpenAI 兼容风格）。

`IMAGE_GEN_BASE_URL` 可以填基础地址或完整的 `/images/generations` 路径，程序会自动规范化。接口返回结构若与这两种都不同，可在 `utils/image_gen_utils.py:generate_cover_image` 中扩展分支。

### 替换 TTS

默认走 edge-tts，切换入口是 `utils/tts_utils.py:synthesize_segments`：它接收对话脚本、主持人/嘉宾音色，返回 `(音频片段路径列表, 警告列表)`，片段可以是 FFmpeg 能解码的任意格式，拼接节点会统一重采样并输出 MP3。改这里即可接入其他 TTS；若用按次限字的 HTTP 接口（例如单次 200 字上限的免费接口），需要先把台词切分后多次请求再合并。前端音色下拉项在 `frontend/src/lib/voices.ts`，后端默认值在 `.env` 的 `VOICE_HOST` / `VOICE_GUEST`，两处要保持一致。

### 替换搜索服务

内置工具在 `mcp_server/tavily_mcp_server.py`，接口名为 `web_search(query, max_results, search_depth)`；换成其他搜索服务时保留这个工具签名即可，客户端在 `mcp_client/mcp_client_wrapper.py`。

## 目录结构

```text
url2podcast/
├── main.py                     FastAPI 入口与 CLI
├── graph/                      LangGraph 节点、状态与流程路由
├── utils/                      配置、LLM、TTS、文生图、FFmpeg、数据库等工具
├── mcp_client/ / mcp_server/   Tavily MCP 客户端与内置 stdio 服务
├── frontend/                   React + Vite 前端
├── docs/                       开发文档与代码结构说明
├── images/                     README 使用的图片
├── tests/                      pytest 测试
├── .env.example                配置模板（无密钥）
└── requirements.txt            Python 依赖
```

## 验证与测试

```bash
# 后端
python -m pytest -q

# 前端
cd frontend
npm run lint
npm run build
```

## 常见问题

- **`服务端尚未配置 LLM_API_KEY`（HTTP 503）**：`.env` 未填 `LLM_API_KEY`，或文件不在项目根目录。
- **FFmpeg 探测失败**：`FFMPEG_BIN_PATH` 必须是目录或完整可执行文件路径，且同目录要有 `ffmpeg` 与 `ffprobe`。
- **主持人与嘉宾不能使用同一个音色**：`VOICE_HOST` 与 `VOICE_GUEST` 不能相同，前端也会做同样校验。
- **前端连不上后端**：确认后端在 8000 端口运行；跨域部署时需自行在 FastAPI 中开启 CORS，并设置前端 `VITE_API_BASE_URL`。
- **没有封面或文稿**：封面失败、TTS 部分片段失败都会在任务详情里记录原因，不影响其他产物。

## 安全说明

`.env`、`data/`、`output/`、`node_modules/`、`dist/` 以及 Python/Node 缓存目录均已被忽略，不会进入版本库。请不要把真实 API Key 写进源码、README 或提交记录；若密钥曾经泄露，请到服务商后台立即轮换。
