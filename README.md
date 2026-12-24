# antigravity-mcp-bridge (`agy-mcp`)

[![CI](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

跨專案共用的本地 MCP Server，讓 **Codex CLI**（或其他支援 MCP stdio 的代理）能像呼叫原生工具一樣穩定指揮 **Google Antigravity CLI (`agy`)**。

## 功能一覽

- **`agy_run`**：主力實作／改檔／測試工具（預設 `--mode auto` + `--sandbox`，自動回傳真實 `changed_files` 與 `conversation_id`）。
- **`agy_review`**：只讀規劃／研究／Code Review 工具（採用嚴格預設只讀無頭權限 + `--sandbox`，直接內文回覆且不改檔）。
- **`agy_resume`**：透過 `conversation_id` 延續對話上下文進行多輪追問與打回修正。
- **`agy_start_job` / `agy_job_status` / `agy_cancel_job`**：非同步背景任務管理，支援超長任務與多 git worktree 平行派工，並在 server 關閉時自動清理殘留行程。
- **`agy_info`**：環境健檢、安全白名單檢視與可用模型清單查詢。
- **內建防護**：無 shell 參數組裝、路徑白名單（`AGY_ALLOWED_ROOTS`）、沙箱鎖定（`AGY_ALLOW_UNSANDBOXED`）、超長 Prompt 自動轉暫存檔與清理、逾時子行程樹強制終止、`calls.jsonl` 稽核紀錄。

## 前置需求

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- 已安裝並完成登入的 Google Antigravity CLI（`agy`）
- Codex CLI（或其他 MCP client）

## 安裝

```bash
git clone https://github.com/ijustwanthighergrade/antigravity-mcp-bridge.git
cd antigravity-mcp-bridge
uv sync
```

## 測試

執行單元測試與 MCP stdio 協定握手測試：

```bash
uv run pytest -v
```

執行真實 `agy` 本機整合測試（需本機已登入 `agy`）：

```bash
# macOS / Linux
AGY_RUN_LIVE_TESTS=1 uv run pytest tests/test_live_integration.py -v

# Windows PowerShell
$env:AGY_RUN_LIVE_TESTS = "1"
uv run pytest tests/test_live_integration.py -v
```

## Codex 設定（`~/.codex/config.toml`）

將以下設定加入你的 Codex 設定檔（完整範本見 [`examples/codex-config.toml`](examples/codex-config.toml)），並把 `<PATH_TO_AGY_MCP>` 與 `<PATH_TO_YOUR_PROJECTS>` 換成你的本機實際路徑。

### macOS / Linux

```toml
[mcp_servers.agy]
command = "<PATH_TO_AGY_MCP>/.venv/bin/python"
args = ["<PATH_TO_AGY_MCP>/src/agy_mcp/server.py"]
startup_timeout_sec = 30.0
tool_timeout_sec = 600.0

[mcp_servers.agy.env]
# 選填：若 agy 不在 PATH 中才需要明確指定
# AGY_BIN = "/path/to/agy"
AGY_ALLOWED_ROOTS = "<PATH_TO_YOUR_PROJECTS>"
AGY_ALLOW_UNSANDBOXED = "false"
AGY_DEFAULT_TIMEOUT_SEC = "300"
```

### Windows

```toml
[mcp_servers.agy]
command = '<PATH_TO_AGY_MCP>\.venv\Scripts\python.exe'
args = ['<PATH_TO_AGY_MCP>\src\agy_mcp\server.py']
startup_timeout_sec = 30.0
tool_timeout_sec = 600.0

[mcp_servers.agy.env]
# 選填：若 agy.exe 不在 PATH 中才需要明確指定
# AGY_BIN = 'C:\Users\<YOU>\AppData\Local\agy\bin\agy.exe'
AGY_ALLOWED_ROOTS = '<PATH_TO_YOUR_PROJECTS>'
AGY_ALLOW_UNSANDBOXED = "false"
AGY_DEFAULT_TIMEOUT_SEC = "300"
```

> **提示**：Codex 預設 `tool_timeout_sec` 為 60 秒，建議調高到 `600.0` 以上；超過 10 分鐘的大型任務建議請 Codex 改用 `agy_start_job` + `agy_job_status`。

### 安裝 Codex 派工指引（Skill）

將 [`examples/codex-skill-agy-delegation.md`](examples/codex-skill-agy-delegation.md) 複製為 `~/.codex/skills/agy-delegation/SKILL.md`，讓 Codex 自動知道何時呼叫 `agy_review`、`agy_run`、`agy_resume` 與驗收 `changed_files`。

## 環境變數說明

| 環境變數 | 預設值 | 說明 |
| :--- | :--- | :--- |
| `AGY_BIN` | 自動從 `PATH` 偵測 `agy` | Antigravity CLI 執行檔路徑（選填） |
| `AGY_ALLOWED_ROOTS` | 不限（強烈建議指定） | 允許執行 `cwd` / `add_dirs` 的根目錄清單，使用系統路徑分隔符（Windows 為 `;`，macOS/Linux 為 `:`） |
| `AGY_ALLOW_UNSANDBOXED` | `false` | 是否允許呼叫端傳入 `sandbox=false` |
| `AGY_DEFAULT_MODEL` | 未設定（沿用 `agy` 預設） | 預設模型名稱 |
| `AGY_DEFAULT_EFFORT` | 未設定 | 預設推理強度（`none\|low\|medium\|high\|xhigh\|max`） |
| `AGY_DEFAULT_TIMEOUT_SEC` | `300` | 單次同步呼叫預設逾時秒數 |
| `AGY_MAX_TIMEOUT_SEC` | `1800` | 單次呼叫允許的最大逾時秒數 |
| `AGY_MAX_CONCURRENT_JOBS` | `4` | 同時執行中的背景任務上限 |
| `AGY_LONG_PROMPT_THRESHOLD` | `12000` | 超過此字元數自動寫入暫存檔再請 `agy` 讀取，避免命令列長度限制 |
| `AGY_LOG_DIR` | `<repo>/logs`（套件安裝時為 `~/.agy-mcp/logs`） | JSONL 稽核日誌目錄（設為 `off` 可停用） |

## 疑難排解

- **Codex 啟動 MCP 超時**：確認 `command` 直接指向虛擬環境內的 `python`（不要用 `uvx` 每次啟動抓套件），並確認 `startup_timeout_sec >= 30.0`。
- **`POLICY_ERROR: outside AGY_ALLOWED_ROOTS`**：將新的專案根目錄加入 `AGY_ALLOWED_ROOTS`（Windows 用 `;`、macOS/Linux 用 `:` 分隔）後重啟 Codex。
- **檢視歷史呼叫與用量紀錄**：查看 `<AGY_LOG_DIR>/calls.jsonl`（預設位於專案內的 `logs/calls.jsonl`）。

## License

本專案採用 [MIT License](LICENSE) 授權。
