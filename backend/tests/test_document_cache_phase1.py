"""Unit & integration tests for Dupin v3 Phase 1: 2-Table Persistent Cache & Local Evidence Snapshot."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import main
from app.connectors.document_reader import fetch_and_inspect_document
from app.core.document_cache import DocumentCache, build_evidence_snapshot, hash_bytes
from app.core.graph_store import GraphStore


def _make_sample_xlsx_bytes(rows: list[list[str]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


@pytest.mark.asyncio
async def test_two_table_cache_url_hit_content_dedup_and_503_stale_fallback(tmp_path: Path) -> None:
    db_path = tmp_path / "phase1_cache.db"
    xlsx_bytes = _make_sample_xlsx_bytes(
        [
            ["STT", "Họ và tên", "Ngày sinh", "Lớp"],
            ["1", "Trần Minh A", "01/01/2006", "12A1"],
            ["2", "Lê Hoàng Mẫu", "15/05/2007", "12A2"],
        ]
    )

    call_log: list[str] = []
    mode = {"status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        call_log.append(str(request.url))
        if mode["status"] != 200:
            return httpx.Response(mode["status"], text="Service Unavailable")
        return httpx.Response(
            200,
            content=xlsx_bytes,
            headers={
                "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "etag": '"v1-roster"',
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        # 1. Cold fetch -> network call happens, parses & caches in both tables
        r1 = await fetch_and_inspect_document(
            "https://school.example.edu.vn/files/roster_2025.xlsx",
            ["Lê Hoàng Mẫu"],
            client=client,
            db_path=db_path,
        )
        assert r1["ok"] is True
        assert r1["cache_hit"] is False
        assert len(r1["excerpts"]) == 1
        assert len(call_log) == 1

        # 2. Second query for ANOTHER classmate on same URL -> 0 network calls!
        r2 = await fetch_and_inspect_document(
            "https://school.example.edu.vn/files/roster_2025.xlsx",
            ["Trần Minh A"],
            client=client,
            db_path=db_path,
        )
        assert r2["ok"] is True
        assert r2["cache_hit"] is True
        assert len(r2["excerpts"]) == 1
        assert len(call_log) == 1  # Still 1: zero outbound network calls!

        # 3. Different URL serving identical bytes -> content_sha256 dedup (1 unique_contents, 2 url_entries)
        r3 = await fetch_and_inspect_document(
            "https://mirror.example.org/backup/roster_copy.xlsx",
            ["Lê Hoàng Mẫu"],
            client=client,
            db_path=db_path,
        )
        assert r3["ok"] is True
        assert r3["cache_hit"] is True
        stats = DocumentCache(db_path).stats()
        assert stats["url_entries"] == 2
        assert stats["unique_contents"] == 1

        # 4. Expire URL entry & simulate origin HTTP 503 -> must serve stale cache!
        import sqlite3

        with sqlite3.connect(db_path) as conn:
            conn.execute("UPDATE document_url_cache SET expires_at = 0")
        mode["status"] = 503
        r4 = await fetch_and_inspect_document(
            "https://school.example.edu.vn/files/roster_2025.xlsx",
            ["Lê Hoàng Mẫu"],
            client=client,
            db_path=db_path,
        )
        assert r4["ok"] is True
        assert r4["served_from_stale_cache"] is True
        assert len(r4["excerpts"]) == 1


def test_evidence_snapshot_pins_column_headers_at_deep_row_and_api_endpoints(tmp_path: Path, monkeypatch) -> None:
    test_store = GraphStore(tmp_path / "phase1_api.db")
    monkeypatch.setattr(main, "store", test_store)
    client = TestClient(main.app)

    # Build a 450-line table with header on line 1 and target at line 401
    lines = ["STT | Họ và tên | Ngày sinh | Lớp"]
    for i in range(1, 450):
        if i == 400:
            lines.append("400 | Phạm Minh Thử | 20/10/2007 | 12A9")
        else:
            lines.append(f"{i} | Học sinh Mẫu {i} | 01/01/2007 | 12A1")
    full_text = "\n".join(lines)

    cache = DocumentCache(test_store.db_path)
    target_url = "https://pdfcoffee.example.com/danh-sach-lop-12-pdf-free.html"
    cache.put(
        url=target_url,
        content_sha256=hash_bytes(full_text.encode("utf-8")),
        doc_type="pdf",
        extracted_text=full_text,
    )

    # Direct helper check
    snap = build_evidence_snapshot(full_text, ["Phạm Minh Thử"], window=10)
    assert snap["column_headers"] == ["STT", "Họ và tên", "Ngày sinh", "Lớp"]
    assert snap["window_start"] == 391
    assert snap["window_end"] == 411
    assert any(ln["is_match"] and "Phạm Minh Thử" in ln["text"] for ln in snap["lines"])

    # API endpoint checks
    resp = client.get(
        "/api/cache/document/snapshot",
        params={"url": target_url, "terms": "Phạm Minh Thử", "window": 10},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is True
    assert data["column_headers"] == ["STT", "Họ và tên", "Ngày sinh", "Lớp"]
    assert "web.archive.org/web/*/" in data["wayback_url"]
    assert len(data["lines"]) == 21  # ±10 lines around line 401

    st = client.get("/api/cache/document/stats").json()
    assert st["url_entries"] == 1
    assert st["unique_contents"] == 1

    clr = client.delete("/api/cache/document").json()
    assert clr["deleted_urls"] == 1
    assert clr["deleted_contents"] == 1
