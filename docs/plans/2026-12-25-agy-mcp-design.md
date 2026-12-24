# `agy-mcp` 設計書：讓 Codex 長期穩定指揮 Antigravity CLI

- **日期**：2026-12-25
- **定位**：跨專案共用的本地 MCP Server（支援 Windows / macOS / Linux）
- **狀態**：已定案並完成 v1 實作（納入全部 F1～F6 功能）

---

## 1. 背景與目標

希望在日常開發中，讓 **Codex CLI** 能夠像呼叫原生工具一樣穩定指揮 **Google Antigravity CLI (`agy`)**，支援：

1. **清楚的角色分工**：Codex 負責主導、拆任務與驗收；Antigravity 負責實作、測試，或提供只讀架構建議／第二意見。
2. **多輪上下文延續**：透過 `conversation_id` 持續追問與打回修正，不需每次重貼背景。
3. **跨專案即開即用**：單一安裝後，無論 Codex 在哪個 repo 或 git worktree 啟動都能呼叫。
4. **跨平台穩定性與安全護欄**：避免 shell 引號跳脫、Windows 32KB 命令列長度上限、60 秒預設超時、或孤兒進程殘留。

---

## 2. 系統架構與資料流

- **語言與執行環境**：Python 3.11+ 與 `uv` 管理獨立虛擬環境（`.venv`）。
- **MCP 框架**：官方 `mcp` Python SDK v2（`MCPServer`），使用 `stdio` transport，並為工具標註 `ToolAnnotations`（`readOnlyHint` 等）。
- **Codex 啟動方式**：直接執行 `.venv` 內的 Python 直譯器，避免 `cmd /c` / `uvx` 啟動慢或抓套件超時。

---

## 3. 工具清單（v1 全功能：核心 + F1～F6）

1. **`agy_run`**：主力實作工具（預設 `--mode auto` + `--sandbox`，可切 `accept-edits`，含 `changed_files`、`json_schema`）。
2. **`agy_review`**：只讀規劃／研究／Code Review 工具（採用無頭預設只讀權限 + `--sandbox` 並直接內文回覆，避免觸發 `--mode plan` 互動等待核准，含 `json_schema`）。
3. **`agy_resume`**：帶 `conversation_id` 多輪追問與修正。
4. **`agy_start_job` / `agy_job_status` / `agy_cancel_job`**（F5）：非同步背景任務管理，支援超長任務與平行 worktree，並於 server 關閉時自動終止所有殘留任務。
5. **`agy_info`**（F6）：環境健檢、白名單設定檢視與 `agy models` 查詢。

內建橫切能力：
- **F1**：執行前後 `git status --porcelain` + mtime/size 指紋比對，準確回報 `changed_files`。
- **F2**：`AGY_ALLOWED_ROOTS` 路徑白名單（支援系統 `os.pathsep`）、`AGY_ALLOW_UNSANDBOXED` 沙箱保護、預設 model/effort/timeout 控制。
- **F3**：原生 `--json-schema` 結構化輸出支援。
- **F4**：`calls.jsonl` 呼叫稽核日誌。
- **長 Prompt 防護**：超過閾值自動寫入 `<cwd>/.agy-mcp-tmp/` 並於 `finally` 清理。
- **逾時與進程樹清理**：Windows 下透過 `taskkill /PID <pid> /T /F`、POSIX 下透過 `terminate()` / `kill()` 確保無孤兒進程。

---

## 4. 驗收標準（AC-1 ～ AC-4）

- **AC-1**：單元測試、安全護欄測試（路徑穿越、白名單、沙箱鎖定、argv 組裝、JSON 容錯解析、背景任務生命週期）與真實 MCP stdio 協定握手全數通過。
- **AC-2**：本機針對真實 `agy` 跑過 `agy_review`、`agy_run`（含 `changed_files`）、`agy_resume`、長 Prompt (>20KB)、超時終止與 `agy_info`。
- **AC-3**：真實 Codex CLI 載入 `agy` MCP server，並完成只讀調用與實作／追問閉環。
- **AC-4**：`calls.jsonl` 正確紀錄呼叫，且 `README.md` 與 Codex Skill 就位。
