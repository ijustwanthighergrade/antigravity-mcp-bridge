# antigravity-mcp-bridge (`agy-mcp`)

[![CI](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

把 **Google Antigravity CLI (`agy`)** 變成一個標準的本地 **MCP（Model Context Protocol）工具伺服器**，讓你可以直接從 **Codex CLI**、**Claude Code**、**Cursor**、**VS Code Copilot**、**Windsurf**、**Cline / Roo Code** 或 **Claude Desktop** 裡指揮 Antigravity 幫你寫程式、做 Code Review、跑測試、甚至在背景平行開發。

> 想深入了解底層原理、完整工具參數與安全機制，請見 **[專案 Wiki](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki)**。

---

## 為什麼需要它？

- **多模型互補協作**：例如讓 Codex / Claude 負責拆規格與審查 diff，讓 Antigravity 負責實作、除錯或提供只讀第二意見。
- **真正的多輪協作**：每次執行會回傳 `conversation_id`，審查發現問題時直接用 `agy_resume` 叫 Antigravity 接著修，不必重貼上下文。
- **防 AI 改檔幻覺**：執行前後自動比對 `git status` 與檔案指紋，直接回報真實的 `changed_files`。
- **預設安全護欄**：白名單目錄限制（`AGY_ALLOWED_ROOTS`）、預設開啟 `--sandbox`、無 shell 呼叫避免跳脫注入、超時自動回收子行程樹。

---

## 3 分鐘快速上手

### 步驟 1：確認前置工具並安裝

前置需求：Python 3.11+、[uv](https://docs.astral.sh/uv/)，以及已完成登入的 Antigravity CLI（可先執行 `agy models` 確認正常）。

```bash
git clone https://github.com/ijustwanthighergrade/antigravity-mcp-bridge.git
cd antigravity-mcp-bridge
uv sync
```

### 步驟 2：接到你正在用的 AI 工具

以下範例中的：
- `<PATH_TO_AGY_MCP>`：換成你剛剛 clone 的 `antigravity-mcp-bridge` 絕對路徑。
- `<PATH_TO_YOUR_PROJECTS>`：換成允許 Antigravity 存取的專案根目錄（多個路徑用 Windows `;` 或 macOS/Linux `:` 分隔）。
- Python 路徑：macOS / Linux 用 `.venv/bin/python`，Windows 用 `.venv\Scripts\python.exe`。

#### Codex CLI（`~/.codex/config.toml`）

```toml
# macOS / Linux（Windows 請改用 .venv\Scripts\python.exe 與 Windows 路徑）
[mcp_servers.agy]
command = "<PATH_TO_AGY_MCP>/.venv/bin/python"
args = ["<PATH_TO_AGY_MCP>/src/agy_mcp/server.py"]
startup_timeout_sec = 30.0
tool_timeout_sec = 600.0

[mcp_servers.agy.env]
AGY_ALLOWED_ROOTS = "<PATH_TO_YOUR_PROJECTS>"
AGY_ALLOW_UNSANDBOXED = "false"
AGY_DEFAULT_TIMEOUT_SEC = "300"
```

> 強烈建議順手把 [`examples/codex-skill-agy-delegation.md`](examples/codex-skill-agy-delegation.md) 複製到 `~/.codex/skills/agy-delegation/SKILL.md`，讓 Codex 自動學會何時該用只讀審查、何時該派工與驗收 diff。

#### Claude Code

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

#### Cursor / Windsurf / Cline / Roo Code / Claude Desktop

在對應的 MCP JSON 設定檔（例如 `.cursor/mcp.json`、`claude_desktop_config.json`，完整範本見 [`examples/mcp-servers.json`](examples/mcp-servers.json)）加入：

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

#### VS Code Copilot（`.vscode/mcp.json`）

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

### 步驟 3：重開你的 AI 工具，直接用自然語言試跑

先確認連線與環境正常：

> 「幫我呼叫 `agy_info` 確認 Antigravity MCP server 狀態和可用模型。」

---

## 日常怎麼用？實戰對話範例

裝好之後不需要背指令，直接對你的主力 AI 工具（Codex / Claude Code / Cursor 等）這樣講即可：

### 1. 取得只讀第二意見 / Code Review（不改任何檔案）
> 「用 `agy_review` 請 Antigravity 檢視目前專案的 `src/auth.py`，找出潛在的競態條件與安全風險，不要改檔。」

### 2. 派工實作 → 審查 diff → 打回修正（完整協作閉環）
> 「請用 `agy_run` 派給 Antigravity 幫我實作分頁 API 並補上單元測試。完成後你看它的 `changed_files` 和 `git diff` 幫我審查；如果有缺漏，用 `agy_resume` 叫它補齊。」

### 3. 背景執行長任務或平行開發（不卡住目前對話）
> 「我準備了兩個 git worktree（`../wt-api` 跟 `../wt-ui`），幫我用 `agy_start_job` 同時派兩個背景任務給 Antigravity，我先繼續跟你討論文件，等一下再用 `agy_job_status` 查進度。」

### 4. 要求結構化 JSON 審查報告
> 「呼叫 `agy_review` 掃描 `src/` 的錯誤處理問題，透過 `json_schema` 要求回傳 `{findings: [{file, line, severity, suggestion}]}` 格式。」

---

## 提供的 7 個 MCP 工具一覽

| 工具 | 用途 | 預設權限 |
| :--- | :--- | :--- |
| **`agy_review`** | 只讀 Code Review、架構討論、找 Bug | 只讀（不改檔、`--sandbox`） |
| **`agy_run`** | 撰寫程式、重構、執行測試 | 實作（`--mode auto` + `--sandbox`，可切 `accept-edits`） |
| **`agy_resume`** | 帶 `conversation_id` 延續對話追問或修正 | 依需求指定（預設 `auto` + `--sandbox`） |
| **`agy_start_job`** | 背景非同步啟動長任務或平行 worktree 任務 | 立即回傳 `job_id` |
| **`agy_job_status`** | 查詢背景任務進度與完整結果（留空列出全部） | 只讀 |
| **`agy_cancel_job`** | 中止執行中的背景任務並清理子行程樹 | 僅限中止背景任務 |
| **`agy_info`** | 檢查 server 版本、白名單設定與可用模型清單 | 只讀 |

---

## 常用環境變數

| 環境變數 | 預設值 | 說明 |
| :--- | :--- | :--- |
| `AGY_ALLOWED_ROOTS` | 不限（強烈建議指定） | 允許存取的專案根目錄清單（Windows 用 `;`、macOS/Linux 用 `:` 分隔） |
| `AGY_ALLOW_UNSANDBOXED` | `false` | 是否允許呼叫端關閉沙箱（`sandbox=false`） |
| `AGY_BIN` | 自動從 `PATH` 偵測 | 自訂 `agy` 執行檔路徑（`agy` 已在 PATH 時可不填） |
| `AGY_DEFAULT_MODEL` / `AGY_DEFAULT_EFFORT` | 沿用 `agy` 預設 | 統一預設模型與推理強度（`none\|low\|medium\|high\|xhigh\|max`） |
| `AGY_DEFAULT_TIMEOUT_SEC` | `300` | 單次同步呼叫預設逾時秒數（上限由 `AGY_MAX_TIMEOUT_SEC` 控制，預設 `1800`） |
| `AGY_LOG_DIR` | `<repo>/logs`（套件安裝為 `~/.agy-mcp/logs`） | JSONL 稽核日誌目錄（設為 `off` 可停用） |

---

## 完整文件（Wiki）

- **[Wiki 首頁](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki)**
- **[運作原理與系統架構](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Architecture-and-How-It-Works)**：完整資料流圖與 5 大防踩雷設計
- **[工具完整規格（Tools Reference）](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Tools-Reference)**：所有工具參數、回傳欄位與使用範例
- **[安全與護欄設計](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Security-and-Policy-Model)**：路徑白名單、沙箱鎖定、只讀保證與稽核紀錄
- **[多 Client 設定與疑難排解](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Multi-Client-Setup-and-Troubleshooting)**：各家工具設定細節與常見錯誤排解

---

## 開發與測試

```bash
# 單元測試與真實 MCP stdio 協定握手測試
uv run pytest -v

# 本機真實 agy 整合測試（需已登入 agy）
# macOS / Linux
AGY_RUN_LIVE_TESTS=1 uv run pytest tests/test_live_integration.py -v
# Windows PowerShell
$env:AGY_RUN_LIVE_TESTS = "1"; uv run pytest tests/test_live_integration.py -v
```

## License

本專案採用 [MIT License](LICENSE) 授權。
