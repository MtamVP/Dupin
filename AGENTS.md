# AGENTS.md — Hướng dẫn Vận hành Dupin dành cho AI Agents

Tài liệu này dành cho các AI Coding & Research Agents (**Antigravity, Claude Code, Codex, Cursor, ChatGPT**) khi đọc, vận hành hoặc mở rộng kho mã nguồn **Dupin**.

## 1. Sứ mệnh & Bản chất Hệ thống
**Dupin** là hệ thống **Local-First Multi-Agent OSINT & 8D Entity Resolution Knowledge Graph** chạy trên máy người dùng. Thay vì quét username máy móc như các công cụ OSINT thế hệ cũ, Dupin hợp tác cùng con người để:
- Bóc tách dữ liệu công khai (Public OSINT only) thành **8 nhóm đặc trưng đa chiều** (`FeatureCategory`) có độ bất định và ràng buộc loại trừ (`NEGATIVE`).
- Điều tra theo cây giả thuyết **MCTS (UCB1)** có quay lui (`DEAD_END_BACKTRACKED`) và vòng lặp **Reflexion** tự học từ khóa loại trừ.
- Kiểm chứng trích dẫn gốc chống ảo giác (**CriticVerifierAgent**) và dự đoán liên kết ẩn (**Adamic-Adar**).

> **Ranh giới Bắt buộc (Ethical & Legal Guardrails):**
> - Chỉ xử lý dữ liệu công khai (Public OSINT).
> - Tuyệt đối không vượt tường đăng nhập, không tự động giải/vượt CAPTCHA, không cào dữ liệu riêng tư.
> - Với nền tảng đóng (như Facebook), sử dụng cơ chế **Human-in-the-loop** (sinh Boolean Dork cho con người kiểm tra và nhận snippet công khai người dùng cung cấp).

## 2. Bản đồ cho AI (AI-Native Entrypoints)
- `llms.txt`: Bản đồ tóm tắt toàn bộ công cụ, thuật toán, API và Playbook.
- `llms-full.txt`: Tài liệu kỹ thuật đầy đủ đã chọn lọc để nạp vào context AI trong 1 lần đọc.
- `catalog.json`: Danh mục máy đọc được (machine-readable) toàn bộ Agents, Connectors, MCP Tools, Playbooks và Endpoints.
- `SKILL.md`: Định nghĩa Skill chuẩn để cài Stalker++ trực tiếp vào AI Agent.

## 3. Cách AI Agent Kết nối & Điều khiển Stalker++ (MCP & CLI)

### Cách 1: Qua MCP Server (Stdio)
```powershell
cd backend
.\.venv\Scripts\python.exe -m app.mcp_server
```
### Cách 2: Qua MCP HTTP Endpoint (JSON-RPC 2.0) — Bộ công cụ Cốt lõi cho AI Agent (MCP-First)
Khởi chạy server (`docker compose up -d` hoặc `uvicorn app.main:app --port 8000`) và gửi POST tới `http://127.0.0.1:8000/api/mcp` với các method `initialize`, `tools/list`, `tools/call`.

**Quy trình 7 công cụ cốt lõi khuyên dùng (Tier-1 Core Agent Playbook):**
1. `dupin_manage_workspace`: Liệt kê, xem hoặc tạo cuộc điều tra (workspace) mới độc lập ngay qua MCP (`action: "list" | "create" | "get"`).
2. `dupin_sync_chat_turn`: Đồng bộ 2 chiều nguyên văn câu hỏi của người dùng (`user_prompt`) khi bắt đầu và báo cáo đầy đủ + nguồn (`assistant_report`, `sources`) trực tiếp lên khung Chat giao diện Dupin (`http://localhost:8000`).
3. `dupin_search_web`: Tìm kiếm công khai (ưu tiên **Serper API** + tự động gọi `/resolve` giải mã link `google.com/goto?url=...`, fallback SearXNG/DDGS khi chưa có key Serper).
4. `dupin_read_doc_cached`: Đọc PDF/XLSX/OCR có cache (giới hạn 25 MB), hỗ trợ **`exact_word=true`** (chống khớp nhầm chuỗi con như `SALA` trong `Mesalazin`), **`column_filter`** (lọc chính xác theo cột bảng Excel, VD `{"Nhà thầu": "SALA"}`), tự hạ chuẩn SSL cho cổng `.gov.vn` cũ và **cắt lát OCR theo khoảng trang (`start_page`, `end_page`, `max_ocr_pages=15`)** cho file PDF scan 30–50+ trang kèm cache từng dải trang trong SQLite.
5. `dupin_fetch_page_structured`: Tải trang web công khai (xử lý redirect + legacy SSL), trả về đoạn trích sạch, bảng HTML, link file `.pdf`/`.xlsx` đính kèm và khối JSON nhúng trong `<script>` (đặc trị `dauthau.asia`, `medibase.vn`, `masothue.com`, `soyte.*.gov.vn`).
6. `dupin_save_dossier` & `dupin_upsert_graph_batch`: Lưu dữ kiện đã xác thực vào cột **Hồ sơ (Dossier)** (hỗ trợ Mục tiêu chính + Người liên quan) và nạp hàng loạt Node + Edge vào **Đồ thị 8 chiều** bằng tên thực thể trong 1 lần gọi.
7. `dupin_compile_case_dossier`: Gom toàn bộ lịch sử hội thoại + Hồ sơ + Đồ thị + Nguồn thành **Unified Case Bundle**, đồng thời **tự động xuất & lưu sẵn file PDF WeasyPrint** (`save_pdf=true` mặc định) vào `backend/data/exports/` và trả về đường dẫn file cục bộ (`saved_pdf.path`) kèm link tải web. **BẮT BUỘC gọi ở bước cuối mọi chuyên án** để bàn giao file PDF hoàn chỉnh cho người dùng.
8. `dupin_batch_pipeline` *(Code Mode Batching)*: Gom tối đa 6 tìm kiếm + 6 tài liệu PDF/XLSX + 6 trang web vào **1 lần gọi MCP duy nhất** chạy song song, tự khử trùng URL, hỗ trợ lọc `gatekeeper_profile` và chỉ trả về dữ kiện đã lọc (`exact_word`, `column_filter`), giúp giảm ~70–90% số vòng gọi MCP và token tiêu thụ.
9. `dupin_gatekeeper_score`: Chấm điểm và phân loại hàng loạt tới 40 kết quả tìm kiếm bằng **Google `gemini-decision-1` (Decisions API, 0 output tokens)** kèm fallback tự động về Layer 2 Gatekeeper nội bộ (`ACCEPT`/`REVIEW`/`REJECT` + gợi ý nhãn `SỰ THẬT`/`SUY LUẬN`/`CẦN XÁC MINH`).
10. `dupin_find_cross_case_links`: Tự động đối chiếu thực thể, Mã số thuế (`MST`), `ORCID`, email và nguồn trích dẫn trùng khớp giữa chuyên án hiện tại với toàn bộ các workspace khác trong SQLite.
11. `dupin_list_plugins`, `dupin_run_plugin` & `dupin_run_event_cascade`: Liệt kê trạng thái bật/tắt của từng OSINT Plugin, chạy trực tiếp 1 plugin cụ thể hoặc thả hạt giống sự kiện (`HANDLE_FOUND`, `EMAIL_FOUND`, `DOMAIN_FOUND`, `PHONE_FOUND`) để `EventDrivenPluginBus` tự chạy dây chuyền đa chặng.
12. `dupin_archive_evidence`: Đóng băng bản sao URL công khai (hoặc văn bản gốc) vào **Evidence Vault** kèm mã băm `SHA-256` bất biến để bằng chứng luôn đối chiếu được offline kể cả khi nguồn gốc bị gỡ.
13. `dupin_find_hidden_paths` & `dupin_merge_entities`: Dựng **Đồ thị Toàn cục** xuyên mọi chuyên án để tìm đường nối ngắn nhất 2–5 hop qua `MST`, `ORCID` và thực thể chung; gộp các node trùng tên về 1 thực thể chuẩn.
14. `dupin_search_evidence_vault`: Tìm kiếm lai (FTS5 `bm25` + chuẩn hóa tiếng Việt) tức thì trong toàn bộ kho PDF/XLSX/OCR đã lưu cục bộ (`< 100 ms`).
15. `dupin_manage_hypotheses`: Quản lý **Ma trận Giả thuyết Cạnh tranh (ACH)** chuẩn Bellingcat (`supporting`, `contradicting`, `gaps`, `confidence`) trực tiếp cho chuyên án.
16. `dupin_graph_intelligence`: Phân tích Adamic-Adar dự đoán liên kết ẩn, chia cụm cộng đồng (Community Detection), tìm nút cầu nối và liệt kê các cạnh `HYPOTHESIS` cần xác minh kèm truy vấn tìm kiếm gợi ý cho Agent.
17. `dupin_verify_graph_edge`: Cập nhật trạng thái xác minh (`VERIFIED`/`HYPOTHESIS`/`REJECTED`), độ tin cậy, trích dẫn và nguồn gốc cho 1 cạnh cụ thể trên Đồ thị Tri thức.

*(Các tool bổ trợ chuyên biệt như `dupin_search_wayback_cdx`, `stalker_scan_username`, `stalker_analyze_phone`, `stalker_recon_domain_email`, `stalker_generate_dorks` vẫn được giữ sẵn trong `tools/list` khi cần dùng.)*

> **Quy tắc Đồng bộ 2 chiều MCP ↔ UI Bắt buộc**: Mỗi khi điều tra qua MCP, AI Agent **PHẢI** gọi `dupin_sync_chat_turn` để đẩy nguyên văn câu hỏi người dùng lên giao diện Dupin ngay khi bắt đầu và đẩy nguyên văn báo cáo + thẻ nguồn khi kết thúc, đồng thời gọi `dupin_save_dossier` để lưu các thông tin đã xác thực vào cột Hồ sơ.

## 4. Quy trình Kiểm thử Bắt buộc khi Sửa Code
Mọi thay đổi mã nguồn đều phải vượt qua toàn bộ bộ kiểm thử trước khi hoàn tất:
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
