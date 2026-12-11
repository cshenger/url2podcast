# URL转播客Agent 开发文档（修订版 v1.2）

如果想学习代码实现，请先阅读 [代码结构与学习指南](./代码结构与学习指南.md)。

更新要点：

1. 补充本地 FFmpeg 配置占位、音频拼接流程（主持人/嘉宾分段音频按对话时序合并为一条完整 MP3）；
2. 新增播客封面图生成模块：预留文生图模型地址、API Key、模型名称；由 LLM 根据文章+播客主题生成提示词调用文生图；
3. 原有全部需求保留：Tavily MCP `web_search`、双人不同音色、不限音频时长、SQLite 业务库 + Checkpointer、启动自动清理7天数据、扩展讨论开关；
4. 封面图和音频、文稿一并存入任务记录，前端可直接展示封面。

## 一、项目概述

用户输入网页 URL → 抓取清洗正文 → `enable_extend_discussion` 开关控制是否允许 LLM 自主调用 MCP `web_search` 联网补充资料 → LLM 生成 host / guest 时序对话脚本 → 按角色分别 TTS 生成分段音频 → 调用本地 FFmpeg 按对话顺序拼接全部音频片段为单条 MP3 → LLM 生成封面提示词，调用文生图 API 生成封面图 → 全部产物入库；SQLite 承担业务存储 + LangGraph Checkpointer；程序启动自动清理7天前任务与过期 checkpoint。

外部服务占位汇总

1. LLM
   - `LLM_BASE_URL`：https://api.agnes-ai.cn/v1/chat/completions
   - `LLM_API_KEY`：【请在本地 .env 中配置，勿提交】
   - `LLM_MODEL_NAME`：agnes-3.0-flash
2. MCP Server（内置 Tavily 搜索）
   - MCP Server 连接地址：请自行使用FastMCP开发
   - 工具：`web_search`，参数 `query, max_results, search_depth`
   - `TAVILY_API_KEY`：【请在本地 .env 中配置，勿提交】
   - `_TAVILY_SEARCH_URL = "https://api.tavily.com/search"` 在 MCP 内部
3. 文生图 API（新增）
   - `IMAGE_GEN_BASE_URL`：https://api.agnes-ai.cn/v1/images/generations
   - `IMAGE_GEN_API_KEY`：【请在本地 .env 中配置，勿提交】
   - `IMAGE_GEN_MODEL_NAME`：agnes-image-2.5-flash
4. TTS
   - `VOICE_HOST`：主持人音色
   - `VOICE_GUEST`：嘉宾音色，二者必须不同
5. FFmpeg（新增本地路径配置）
   - `FFMPEG_BIN_PATH`：D:\Program Files\ffmpeg-master-latest-win64-gpl-shared\bin
6. SQLite
   - 业务库：`./data/podcast_store.sqlite`
   - Checkpoint 库：`./data/checkpoint.sqlite`

## 二、项目目录

```
url2podcast/
├── .env
├── requirements.txt
├── main.py
├── data/
│   ├── podcast_store.sqlite
│   └── checkpoint.sqlite
├── graph/
│   ├── __init__.py
│   ├── state.py
│   ├── nodes.py
│   ├── conditional_routes.py
│   └── workflow.py
├── mcp_client/
│   ├── __init__.py
│   └── mcp_client_wrapper.py
├── utils/
│   ├── web_extract.py
│   ├── tts_utils.py
│   ├── ffmpeg_utils.py      # 新增：ffmpeg 音频拼接工具
│   ├── image_gen_utils.py   # 新增：文生图调用、保存封面
│   ├── db_utils.py
│   └── text_split.py
├── output/
│   ├── audio/               # 合并完成音频
│   ├── segments/            # TTS 临时分段音频（可定时清理）
│   └── cover/               # 播客封面图片
└── mcp_server/
    └── tavily_mcp_server.py
```

## 三、.env 完整占位定义

```
# LLM
LLM_BASE_URL=【待替换：LLM地址】
LLM_API_KEY=【待替换：LLM Key】
LLM_MODEL_NAME=【待替换：模型名称】

# MCP 客户端配置
MCP_CONNECTION_TYPE=sse
MCP_SERVER_ENDPOINT=【待替换：你的 MCP Server 端点】

# 文生图（新增）
IMAGE_GEN_BASE_URL=【待替换：文生图模型地址】
IMAGE_GEN_API_KEY=【待替换：文生图 Key】
IMAGE_GEN_MODEL_NAME=【待替换：文生图模型名称】

# TTS
VOICE_HOST=zh-CN-XiaoxiaoNeural
VOICE_GUEST=zh-CN-YunyangNeural

# FFmpeg 本地二进制路径（新增）
FFMPEG_BIN_PATH=【待替换：本机 ffmpeg 完整路径，例如 E:\ffmpeg\bin\ffmpeg.exe】

# 存储与输出
DB_PATH=./data/podcast_store.sqlite
CHECKPOINT_DB_PATH=./data/checkpoint.sqlite
OUTPUT_DIR=./output
RETENTION_DAYS=7
```

## 四、PodcastState（state.py）扩展

```
from typing import TypedDict, Optional, List, Dict, Any

class PodcastState(TypedDict):
    # 用户输入
    url: str
    enable_extend_discussion: bool

    # 网页抓取
    raw_article: Optional[str]
    fetch_error: Optional[str]

    # MCP 搜索
    search_records: List[Dict[str, Any]]
    search_error: Optional[str]

    # 播客脚本
    dialogue_script: Optional[List[Dict[str, str]]]

    # TTS
    audio_segments: Optional[List[str]]   # 按对话顺序的分段音频路径
    final_audio_path: Optional[str]
    tts_error: Optional[str]

    # 封面图（新增）
    cover_prompt: Optional[str]
    cover_image_path: Optional[str]
    image_gen_error: Optional[str]

    # 任务元信息
    task_id: str
    created_at: str
```

## 五、新增模块规范

### 5.1 `utils/ffmpeg_utils.py`

职责：

- 使用配置里 `FFMPEG_BIN_PATH`，不依赖系统 PATH 环境变量；
- 接收有序的分段音频列表，生成 `concat.txt` 列表文件，调用 ffmpeg concat 滤镜按对话时序合并；
- 输出单条 `{task_id}.mp3`；
- 支持可选：段落之间插入短静音（0.3s）；
- 捕获 ffmpeg 不存在、返回码非0、文件损坏等异常，抛出/记录错误；
- 临时分段音频可选择保留或清理（策略：任务成功后保留一段时间，随7天清理逻辑一并清除）。

拼接逻辑要点：

> 顺序严格跟随 `dialogue_script`：host 一句生成一段、guest 一句生成一段，列表顺序不变，ffmpeg 按这个顺序拼接，最终是完整连贯播客。 不限制总时长，ffmpeg 支持长音频合并。

### 5.2 `utils/image_gen_utils.py` 封面生成

流程：

1. 先由 LLM 节点基于原文主题 + 播客对话，生成适合文生图的正向提示词（简洁、适合做播客封面，不包含长文本）；
2. 调用文生图 API，传入提示词；
3. 下载返回图片保存到 `output/cover/{task_id}.png`；
4. 写入 `cover_image_path`；
5. 文生图调用失败写入 `image_gen_error`，**降级策略：音频和文稿照常生成，仅封面缺失，任务不判定失败**。

提示词生成约束（给到 LLM）：

```
根据这篇文章和双人播客对话主题，生成一条适合播客封面的文生图提示词。
要求：构图干净、适合方形封面，不要文字，风格简约商务/科技，提示词控制在80字以内，只输出提示词本身。
```

## 六、Graph 节点更新与新增

节点顺序更新： `init_task` → `fetch_article` →（分支：扩展开启则 MCP 工具调用循环）→ `generate_dialogue_node` → `generate_cover_prompt_node`（新增）→ `tts_synthesis_node` → `ffmpeg_concat_node`（新增）→ `save_result_node` → `end_failed`

### 节点补充说明

1. `generate_cover_prompt_node` 输入：`raw_article`、`dialogue_script`、`search_records` 输出：`cover_prompt` 异常：提示词生成失败，标记 `image_gen_error`，继续后续流程。
2. `tts_synthesis_node` 校验 `VOICE_HOST != VOICE_GUEST`；遍历对话脚本逐句合成音频，按对话顺序填充 `audio_segments`。 单段合成失败记录告警；全部片段失败才进入失败分支。
3. `ffmpeg_concat_node`（新增） 输入：`audio_segments`、`task_id` 调用 `ffmpeg_utils` 拼接；输出 `final_audio_path`；ffmpeg 致命错误进入 `end_failed`。
4. 保存节点 `save_result_node` 入库字段新增：`cover_prompt`、`cover_image_path`、`image_gen_error`。

## 七、条件路由更新

- `route_after_fetch`：抓取成功/失败，再判断扩展开关；
- `tools_condition`：LLM 工具调用循环（web_search）；
- `route_after_cover_prompt`：封面提示词生成无论成败，继续流向 TTS；
- `route_after_tts`：全部 TTS 失败 → end_failed；否则进入 ffmpeg 拼接；
- `route_after_ffmpeg`：拼接成功 → 保存；拼接失败 → end_failed。

## 八、业务表 `podcast_tasks` 新增字段

| 字段                     | 类型     | 说明                       |
| :----------------------- | :------- | :------------------------- |
| task_id                  | TEXT PK  |                            |
| url                      | TEXT     |                            |
| enable_extend_discussion | BOOLEAN  |                            |
| raw_article              | TEXT     |                            |
| search_records           | TEXT     | JSON 搜索结果              |
| dialogue_script          | TEXT     | JSON 对话脚本              |
| cover_prompt             | TEXT     | 封面提示词                 |
| cover_image_path         | TEXT     | 封面图片路径               |
| final_audio_path         | TEXT     | 合并后音频路径             |
| status                   | TEXT     | pending / success / failed |
| error_msg                | TEXT     | 总错误                     |
| image_gen_error          | TEXT     | 封面生成单独错误           |
| tts_error                | TEXT     | TTS 错误                   |
| created_at               | DATETIME |                            |

## 九、Checkpointer & 7 天清理

- 启动流程不变：初始化表 → 删除 7 天前业务任务 → 清理对应 checkpoint；
- 同步清理 output 下 audio / segments / cover 目录里早于7天的文件；
- 清理逻辑统一在 `db_utils.py`，文件清理和数据库记录清理原子对齐。

## 十、前端返回结构（新增封面字段）

```
{
  "task_id": "xxx",
  "status": "success",
  "url": "xxx",
  "dialogue_script": [...],
  "cover_image_path": "./output/cover/xxx.png",
  "final_audio_path": "./output/audio/xxx.mp3",
  "error_msg": "",
  "image_gen_error": ""
}
```

前端播放器区域可以直接展示封面图片 + 音频播放器。

## 十一、异常汇总更新

| 环节                        | 策略                                       |
| :-------------------------- | :----------------------------------------- |
| 网页抓取失败                | 任务失败                                   |
| MCP 搜索异常                | 记录错误，继续生成脚本                     |
| LLM 脚本/封面提示词生成失败 | 封面提示词失败不阻断；脚本生成失败任务失败 |
| 文生图 API 异常             | image_gen_error 记录，任务正常完成，无封面 |
| TTS 分段部分失败            | 告警；全部失败 → 任务失败                  |
| FFmpeg 拼接失败             | 任务失败                                   |

## 十二、待确认补充项

1. 是否需要流式输出对话脚本？
2. 是否输出 SRT 字幕？
3. 音频段落之间是否固定插入静音；时长多少？
4. 是否需要任务进度实时推送（WebSocket）？
5. 封面图尺寸（例如 512x512 / 1024x1024）、图片格式约束？
6. MCP 连接方式固定为 SSE 还是 stdio？
7. 文生图是否需要传入负面提示词？

## 十三、实现说明（v1.2 代码落地）

1. 技术栈：FastAPI + LangGraph + SQLite + FastMCP 官方 SDK + edge-tts + FFmpeg；LLM 与文生图使用 OpenAI 兼容 HTTP 接口。
2. `FFMPEG_BIN_PATH` 兼容 FFmpeg `bin` 目录与 `ffmpeg.exe` 完整路径，启动时执行版本探测，不依赖系统 PATH。
3. MCP 默认 `stdio`，客户端每次搜索启动本地服务；也支持 `MCP_CONNECTION_TYPE=sse` 与 `MCP_SERVER_ENDPOINT`。扩展讨论最多 2 轮、每轮最多 3 个查询，搜索失败不阻断文稿。
4. 封面提示词在 TTS 前生成；实际文生图在音频拼接后执行。封面失败只写 `image_gen_error`，音频与文稿任务仍为 `success`。
5. 分段间默认插入 0.3 秒静音，可通过 `SEGMENT_SILENCE_SECONDS` 调整；封面默认 `1024x1024` PNG，可通过 `IMAGE_SIZE` 调整。
6. 业务表额外保存 `audio_segments`、`dialogue_error`、`fetch_error`、`search_error`、`updated_at`，便于排查与清理。时间统一使用 UTC ISO 8601。
7. HTTP 接口：
   - `GET /health`：健康检查；
   - `POST /tasks`：提交 `{"url": "https://...", "enable_extend_discussion": false}`，返回 202 与 `task_id`；
   - `GET /tasks/{task_id}`：查询任务及产物字段；
   - `GET /media/audio/{task_id}`：下载 MP3；
   - `GET /media/cover/{task_id}`：下载 PNG 封面。
8. 启动与运行：
   - 安装依赖：`python -m pip install -r requirements.txt`；
   - 配置本地环境：复制 `.env.example` 为 `.env`，填写 LLM、Tavily、文生图密钥与 FFmpeg 路径；
   - 启动 API：`python main.py serve --host 127.0.0.1 --port 8000`；
   - 命令行生成：`python main.py run "https://example.com/article" --extend`；
   - 运行测试：`python -m pytest -q`。
9. 本版本不包含流式脚本、SRT、WebSocket 与独立前端页面；任务状态通过轮询 `GET /tasks/{task_id}` 获取。
10. `.env`、数据库与输出目录已加入 `.gitignore`。文档中的密钥已替换为占位符；已泄露的密钥应在服务商控制台轮换。

## 十四、风险备注新增

1. FFmpeg 路径配置错误会直接导致音频合并失败，程序启动时增加一次 ffmpeg 版本探测校验；
2. 文生图 API 有速率、计费、图片版权风险；
3. edge-tts 长文本容易限流；
4. Tavily 有 credits 消耗；
5. 网页原文版权风险。

如果你接下来要写代码，我可以把 `ffmpeg_utils.py`、`image_gen_utils.py` 一并写出，并且同步更新 graph workflow 代码。