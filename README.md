# antigravity-mcp-bridge (`agy-mcp`)

[![CI](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

跨專案、跨平台的本地 **MCP（Model Context Protocol）Server**，讓任何支援 MCP stdio 的 AI 開發工具（**Codex CLI**、**Claude Code**、**Cursor**、**VS Code Copilot**、**Windsurf**、**Cline / Roo Code**、**Claude Desktop** 等）都能像呼叫原生工具一樣穩定指揮 **Google Antigravity CLI (`agy`)**。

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
- 任一支援 MCP stdio 的 Client（Codex CLI、Claude Code、Cursor、VS Code、Windsurf 等）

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

## 接入各種 MCP Client

> 以下範例中的 `<PATH_TO_AGY_MCP>` 請替換為本專案的實際絕對路徑，`<PATH_TO_YOUR_PROJECTS>` 替換為你允許操作的專案根目錄。  
> Windows 下的虛擬環境 Python 路徑為 `<PATH_TO_AGY_MCP>\.venv\Scripts\python.exe`；macOS / Linux 為 `<PATH_TO_AGY_MCP>/.venv/bin/python`。

### 1. Codex CLI（`~/.codex/config.toml`）

完整範本見 [`examples/codex-config.toml`](examples/codex-config.toml)：

```toml
# macOS / Linux（Windows 請改用 .venv\Scripts\python.exe 與反斜線路徑）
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

- **建議加裝 Codex 派工 Skill**：將 [`examples/codex-skill-agy-delegation.md`](examples/codex-skill-agy-delegation.md) 複製為 `~/.codex/skills/agy-delegation/SKILL.md`。
- **提示**：Codex 預設 `tool_timeout_sec` 為 60 秒，建議調高到 `600.0` 以上；超過 10 分鐘的大型任務建議改用 `agy_start_job` + `agy_job_status`。

### 2. Claude Code

可用 CLI 一行加入，或在專案根目錄建立 `.mcp.json`（見 [`examples/mcp-servers.json`](examples/mcp-servers.json)）：

```bash
# macOS / Linux
claude mcp add agy \
  -e AGY_ALLOWED_ROOTS="<PATH_TO_YOUR_PROJECTS>" \
  -e AGY_ALLOW_UNSANDBOXED="false" \
  -- "<PATH_TO_AGY_MCP>/.venv/bin/python" "<PATH_TO_AGY_MCP>/src/agy_mcp/server.py"
```

```powershell
# Windows PowerShell
claude mcp add agy `
  -e AGY_ALLOWED_ROOTS="<PATH_TO_YOUR_PROJECTS>" `
  -e AGY_ALLOW_UNSANDBOXED="false" `
  -- "<PATH_TO_AGY_MCP>\.venv\Scripts\python.exe" "<PATH_TO_AGY_MCP>\src\agy_mcp\server.py"
```

### 3. Cursor / Windsurf / Cline / Roo Code / Claude Desktop

在對應的 MCP 設定檔（如 `.cursor/mcp.json`、`claude_desktop_config.json`）加入標準 `mcpServers` 區塊（完整範本見 [`examples/mcp-servers.json`](examples/mcp-servers.json)）：

```json
{
  "mcpServers": {
    "agy": {
      "command": "<PATH_TO_AGY_MCP>/.venv/bin/python",
      "args": ["<PATH_TO_AGY_MCP>/src/agy_mcp/server.py"],
      "env": {
        "AGY_ALLOWED_ROOTS": "<PATH_TO_YOUR_PROJECTS>",
        "AGY_ALLOW_UNSANDBOXED": "false",
        "AGY_DEFAULT_TIMEOUT_SEC": "300"
      }
    }
  }
}
```

### 4. VS Code Copilot（`.vscode/mcp.json`）

完整範本見 [`examples/vscode-mcp.json`](examples/vscode-mcp.json)：

```json
{
  "servers": {
    "agy": {
      "type": "stdio",
      "command": "<PATH_TO_AGY_MCP>/.venv/bin/python",
      "args": ["<PATH_TO_AGY_MCP>/src/agy_mcp/server.py"],
      "env": {
        "AGY_ALLOWED_ROOTS": "<PATH_TO_YOUR_PROJECTS>",
        "AGY_ALLOW_UNSANDBOXED": "false",
        "AGY_DEFAULT_TIMEOUT_SEC": "300"
      }
    }
  }
}
```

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

- **Client 啟動 MCP 超時**：確認 `command` 直接指向虛擬環境內的 `python`（不要用 `uvx` 每次啟動抓套件），並確認 client 的 startup timeout 足夠（建議 >= 30 秒）。
- **工具呼叫遇到 Client Timeout**：不同 MCP client 預設單次工具呼叫超時不同（例如 60 秒）；若無法調高該 client 的超時設定，請優先使用 `agy_start_job` + `agy_job_status` 非同步輪詢。
- **`POLICY_ERROR: outside AGY_ALLOWED_ROOTS`**：將新的專案根目錄加入 `AGY_ALLOWED_ROOTS`（Windows 用 `;`、macOS/Linux 用 `:` 分隔）後重啟 MCP client。
- **檢視歷史呼叫與用量紀錄**：查看 `<AGY_LOG_DIR>/calls.jsonl`（預設位於專案內的 `logs/calls.jsonl`）。

## License

本專案採用 [MIT License](LICENSE) 授權。
