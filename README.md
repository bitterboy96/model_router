# Model Router

[![CI](https://github.com/bitterboy96/model_router/actions/workflows/ci.yml/badge.svg)](https://github.com/bitterboy96/model_router/actions/workflows/ci.yml)

一个**生产级最小实现**的模型路由 / API 网关:对外提供 **OpenAI 兼容**接口,底层用 `codex exec`（OpenAI Codex CLI 的无头模式）真正驱动模型,并通过 codex 的 session resume 能力支持**长多轮对话**。内置一个有品味的单文件 Web 控制台。

## 功能

- **OpenAI 兼容端点**：`POST /v1/chat/completions`（流式 SSE + 非流式）、`GET /v1/models`。把现有 OpenAI SDK / 客户端的 `base_url` 指过来即可使用。
- **codex exec 后端**：每次请求 spawn `codex exec --json`，解析 JSONL 事件流（文本、session id、token 用量）后回传。
- **自动接入账号全部模型**：`RELAY_MODELS=auto` 时从 `~/.codex/models_cache.json` 读取当前 codex 账号可用的所有模型并暴露出来——账号能用什么，路由就提供什么。
- **推理强度选择**：任意模型 id 加 `-low` / `-high` / `-xhigh` 后缀即可切换 codex 的 reasoning effort（如 `gpt-5.5-high`），底层映射为 `-c model_reasoning_effort=`。
- **长多轮对话**：请求带 `conversation_id` 时，首轮建会话并记录 session id，后续轮用 `codex exec resume <session_id>` 续接——完整上下文由 codex 侧持久化，每轮只发送新消息。
- **令牌鉴权 + 配额**：DB 管理 `sk-relay-*` 令牌，支持启用/停用、按次配额。
- **用量日志与统计**：记录模型、token 数、延迟、状态。
- **Web 控制台**：`/` 打开，ChatGPT 风格界面，管理令牌、查看日志/统计、内置流式 Playground，支持浅/深色主题。
- **Mock 后端**：未安装 codex 时自动回退到内置确定性后端,零依赖即可跑通与测试。

## 快速开始

```bash
cp .env.example .env          # 修改 RELAY_ADMIN_KEY！
./run.sh                      # 首次会自动建 venv 并装依赖
```

打开 <http://localhost:8000> ，用 `RELAY_ADMIN_KEY` 登录控制台,创建一个令牌。

用任意 OpenAI 客户端调用:

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer sk-relay-xxxxx" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-5.5",
    "messages": [{"role": "user", "content": "你好"}],
    "stream": true
  }'
```

Python SDK:

```python
from openai import OpenAI
client = OpenAI(base_url="http://localhost:8000/v1", api_key="sk-relay-xxxxx")

# 长多轮对话:传 conversation_id,后端用 codex session resume 续接
client.chat.completions.create(
    model="gpt-5.5",
    messages=[{"role": "user", "content": "记住数字 42"}],
    extra_body={"conversation_id": "chat-001"},
)
client.chat.completions.create(
    model="gpt-5.5-high",  # 同一会话续接，并切到 high 推理强度
    messages=[{"role": "user", "content": "我刚让你记住的数字是？"}],
    extra_body={"conversation_id": "chat-001"},
)
```

> 不传 `conversation_id` 时为**无状态模式**:每次把完整 messages 渲染成 prompt,开新的 codex 会话——兼容所有标准 OpenAI 客户端,只是上下文不在 codex 侧复用。

## 前置条件（真实后端）

- 已安装并登录 [OpenAI Codex CLI](https://developers.openai.com/codex/cli)（`codex` 在 PATH 上,`codex login` 完成）。
- `RELAY_BACKEND=auto`（默认）时:检测到 codex 用真实后端,否则用 mock。可强制 `codex` 或 `mock`。

## 模型

`RELAY_MODELS=auto`（默认）会自动接入 codex 账号可用的全部模型。ChatGPT 账号登录下,典型可用模型:

| 模型 | 定位 |
|---|---|
| `gpt-5.5` | 旗舰，复杂编码 / 研究 |
| `gpt-5.4` | 日常编码主力 |
| `gpt-5.4-mini` | 小而快、低成本 |
| `gpt-5.3-codex-spark` | 超快编码模型 |

每个模型支持 `low` / `medium`（默认）/ `high` / `xhigh` 推理强度,通过模型名后缀选择,例如 `gpt-5.4-high`。
可用模型由账号决定;具体列表以 `GET /v1/models` 为准。

> **关于流式**：`codex exec` 只在生成完成时一次性返回完整文本，没有 token 级流式。为兼容 OpenAI 流式协议并保证前端平滑显示,Model Router 在 SSE 层把最终文本**分块回放**（约 60 块、~12ms 间隔）。生成本身的等待是 codex 的固有延迟。

## 配置（.env）

| 变量 | 说明 |
|---|---|
| `RELAY_ADMIN_KEY` | 控制台 / `/admin` 鉴权密钥 |
| `RELAY_BACKEND` | `auto` / `codex` / `mock` |
| `RELAY_CODEX_BIN` | codex 可执行文件 |
| `RELAY_DEFAULT_MODEL` | 请求未指定时的默认模型 |
| `RELAY_MODELS` | `auto`（自动发现）或逗号分隔的模型列表 |
| `RELAY_CODEX_EXTRA_ARGS` | 附加到每次 `codex exec` 的参数（默认只读沙箱） |
| `RELAY_REQUEST_TIMEOUT` | 单轮超时（秒） |
| `RELAY_CODEX_CWD` | codex 运行目录（会话 rollout 存放处） |
| `RELAY_DB_PATH` | SQLite 数据库路径 |
| `RELAY_HOST` / `RELAY_PORT` | 服务监听地址 |

## 测试

```bash
pip install -r requirements.txt
pytest            # 使用 mock 后端,无需安装 codex 即可全部跑通
```

覆盖:鉴权、模型列表、流式/非流式补全、`conversation_id` 多轮续接、令牌停用与配额、日志记录。CI 在 Python 3.9–3.12 上运行。

## 架构

```
client ──OpenAI 协议──▶ FastAPI (model_router/openai_api.py)
                          │  鉴权(deps) · 渲染 prompt(prompt_utils) · SSE 分块回放
                          ▼
                    Backend (model_router/backend.py)
                    ├─ CodexBackend → spawn `codex exec [resume] --json`
                    │                 解析 JSONL：session id / 文本 / usage
                    │                 模型→effort 映射 (_resolve_model)
                    └─ MockBackend  → 确定性回退
                          │
                    模型发现 (model_router/codex_models.py): 读 ~/.codex/models_cache.json
                          │
                    SQLite (model_router/db.py): tokens · request_logs · conversations
                          │
                    Web 控制台 (model_router/static/index.html)
```

`codex exec` 的命令构造集中在 `CodexBackend._build_cmd`;若未来 codex CLI 调整参数,只需改这一处。

## License

[MIT](LICENSE)
