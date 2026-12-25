# antigravity-mcp-bridge (`agy-mcp`)

**[English](README.md)** | 繁體中文

[![CI](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

把 **Google Antigravity CLI (`agy`)** 變成一個標準的本地 **MCP（Model Context Protocol）工具伺服器**，讓你可以直接從 **Codex CLI**、**Claude Code**、**Cursor**、**VS Code Copilot**、**Windsurf**、**Cline / Roo Code** 或 **Claude Desktop** 裡指揮 Antigravity 幫你寫程式、做 Code Review、跑測試、甚至在背景平行開發。

> 想深入了解底層原理、完整工具參數與安全機制，請見 **[專案 Wiki](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki)**。

![系統架構總覽](docs/assets/architecture-overview.png)

---

## 為什麼需要它？

- **多模型互補協作**：例如讓 Codex / Claude 負責拆規格與審查 diff，讓 Antigravity 負責實作、除錯或提供只讀第二意見。
- **即時進度回報（`stream-json`）**：執行中即時推送 MCP Progress Notification，背景任務在 `agy_job_status` 也能看到正在跑第幾步與執行了哪個工具，不再盲等。
- **真正的多輪協作**：每次執行會回傳 `conversation_id`，審查發現問題時直接用 `agy_resume` 叫 Antigravity 接著修，不必重貼上下文。
- **防 AI 改檔幻覺**：執行前後自動比對 `git status` 與檔案指紋，直接回報真實的 `changed_files`。
- **預設安全護欄**：白名單目錄限制（`AGY_ALLOWED_ROOTS`）、預設開啟 `--sandbox`、無 shell 呼叫避免跳脫注入、超時自動回收子行程樹。

---

## 3 分鐘快速上手

### 步驟 1：安裝並確認環境

前置需求：Python 3.11+、[uv](https://docs.astral.sh/uv/)，以及已完成登入的 Antigravity CLI（`agy`）。

```bash
git clone https://github.com/ijustwanthighergrade/antigravity-mcp-bridge.git
cd antigravity-mcp-bridge
uv sync
```

用內建的健檢指令確認環境就緒：

```bash
uv run agy-mcp doctor
```

![快速上手：agy-mcp doctor 與 setup](docs/assets/quickstart-setup-doctor.png)

### 步驟 2：一鍵產生或寫入 Client 設定

內建 `agy-mcp setup` 會自動偵測 `.venv` Python 與 `agy` 路徑，免除手動複製與跳脫反斜線的麻煩：

```bash
# 先預覽設定片段（把 <PATH_TO_YOUR_PROJECTS> 換成你的專案根目錄）
uv run agy-mcp setup --client codex --roots "<PATH_TO_YOUR_PROJECTS>"
uv run agy-mcp setup --client claude --roots "<PATH_TO_YOUR_PROJECTS>"
uv run agy-mcp setup --client cursor --roots "<PATH_TO_YOUR_PROJECTS>"
uv run agy-mcp setup --client vscode --roots "<PATH_TO_YOUR_PROJECTS>"
```

確認沒問題後，加上 `--write` 直接寫入／安全合併到設定檔：

```bash
# Codex CLI：寫入 ~/.codex/config.toml 並一併安裝 agy-delegation Skill
uv run agy-mcp setup --client codex --roots "<PATH_TO_YOUR_PROJECTS>" --write --install-skill

# 專案級設定（自動合併寫入 .mcp.json / .cursor/mcp.json / .vscode/mcp.json）
uv run agy-mcp setup --client claude --roots "<PATH_TO_YOUR_PROJECTS>" --target-dir "<PROJECT_DIR>" --write
uv run agy-mcp setup --client cursor --roots "<PATH_TO_YOUR_PROJECTS>" --target-dir "<PROJECT_DIR>" --write
uv run agy-mcp setup --client vscode --roots "<PATH_TO_YOUR_PROJECTS>" --target-dir "<PROJECT_DIR>" --write
```

如果偏好手動貼設定，範本檔都在 [`examples/`](examples/)：
- [`examples/codex-config.toml`](examples/codex-config.toml) ＋ [`examples/codex-skill-agy-delegation.md`](examples/codex-skill-agy-delegation.md)
- [`examples/mcp-servers.json`](examples/mcp-servers.json)（Claude Code、Cursor、Windsurf、Cline、Roo Code、Claude Desktop）
- [`examples/vscode-mcp.json`](examples/vscode-mcp.json)（VS Code Copilot）

### 步驟 3：重開你的 AI 工具，直接用自然語言試跑

> 「幫我呼叫 `agy_info` 確認 Antigravity MCP server 狀態和可用模型。」

---

## 日常怎麼用？實戰對話範例

![多代理協作閉環示範](docs/assets/workflow-loop-demo.png)

裝好之後不需要背指令，直接對你的主力 AI 工具（Codex / Claude Code / Cursor 等）這樣講即可：

### 1. 取得只讀第二意見 / Code Review（不改任何檔案）
> 「用 `agy_review` 請 Antigravity 檢視目前專案的 `src/auth.py`，找出潛在的競態條件與安全風險，不要改檔。」

### 2. 派工實作 → 審查 diff → 打回修正（完整協作閉環）
> 「請用 `agy_run` 派給 Antigravity 幫我實作分頁 API 並補上單元測試。完成後你看它的 `changed_files` 和 `git diff` 幫我審查；如果有缺漏，用 `agy_resume` 叫它補齊。」

### 3. 背景執行長任務或平行開發（不卡住目前對話）
> 「我準備了兩個 git worktree（`../wt-api` 跟 `../wt-ui`），幫我用 `agy_start_job` 同時派兩個背景任務給 Antigravity，我先繼續跟你討論文件，等一下再用 `agy_job_status` 看即時進度。」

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
| **`agy_job_status`** | 查詢背景任務即時進度與完整結果（留空列出全部） | 只讀 |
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
- **[運作原理與系統架構](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Architecture-and-How-It-Works)**
- **[工具完整規格（Tools Reference）](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Tools-Reference)**
- **[安全與護欄設計](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Security-and-Policy-Model)**
- **[多 Client 設定與疑難排解](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Multi-Client-Setup-and-Troubleshooting)**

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
