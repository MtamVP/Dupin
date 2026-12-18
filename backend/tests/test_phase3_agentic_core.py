"""Phase 3 Agentic Dupin verification tests:
1. Plugin enable/disable persistence & direct runner (`PATCH /api/plugins/{id}`, `dupin_list_plugins`, `dupin_run_plugin`, `dupin_run_event_cascade`).
2. Evidence Vault SHA-256 chain-of-custody (dedup archiving, REST endpoints, file serving, `dupin_archive_evidence`).
3. Live SSE Event Hub pub/sub delivery during MCP tool execution.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.core.evidence_vault import EvidenceVault
from app.core.graph_store import GraphStore
from app.core.live_events import LiveEventHub
from app.core.schemas import WorkspaceCreate
import app.main as main_mod
from app.mcp_server import handle_mcp_request
from app.plugins.registry import PluginRegistry


@pytest.mark.asyncio
async def test_plugin_toggle_runner_and_event_cascade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "plugins_test.db"
    store = GraphStore(db_file)
    reg = PluginRegistry()

    monkeypatch.setattr(main_mod, "store", store)
    monkeypatch.setattr(main_mod, "plugin_registry", reg)
    client = TestClient(main_mod.app)

    # 1. Disable phone plugin and confirm persistence + MCP list_plugins reflects disabled state
    t_resp = client.patch("/api/plugins/phone_footprint_analyzer", json={"enabled": False})
    assert t_resp.status_code == 200
    assert t_resp.json()["enabled"] is False

    mcp_list = await handle_mcp_request(
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "dupin_list_plugins", "arguments": {}}},
        store,
    )
    pdata = json.loads(mcp_list["result"]["content"][0]["text"])
    phone_entry = next(p for p in pdata["plugins"] if p["id"] == "phone_footprint_analyzer")
    assert phone_entry["enabled"] is False

    # Disabled plugin refuses direct run cleanly
    disabled_run = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "dupin_run_plugin", "arguments": {"plugin_id": "phone_footprint_analyzer", "query": "0904110089"}},
        },
        store,
    )
    d_out = json.loads(disabled_run["result"]["content"][0]["text"])
    assert d_out["ok"] is False

    # 2. Re-enable and execute directly + via event cascade
    client.patch("/api/plugins/phone_footprint_analyzer", json={"enabled": True})
    ok_run = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "dupin_run_plugin", "arguments": {"plugin_id": "phone_footprint_analyzer", "query": "0904110089"}},
        },
        store,
    )
    ok_out = json.loads(ok_run["result"]["content"][0]["text"])
    assert ok_out["ok"] is True
    assert ok_out["mode"] == "event"
    assert len(ok_out["notes"]) >= 1

    cas_run = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {
                "name": "dupin_run_event_cascade",
                "arguments": {"seed_events": [{"event_type": "PHONE_FOUND", "value": "0904110089"}], "max_hops": 1},
            },
        },
        store,
    )
    cas_out = json.loads(cas_run["result"]["content"][0]["text"])
    assert cas_out["ok"] is True
    assert len(cas_out["trace"]) >= 1


@pytest.mark.asyncio
async def test_evidence_vault_sha256_rest_and_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "vault_test.db"
    store = GraphStore(db_file)
    ws = store.create_workspace(WorkspaceCreate(name="Evidence Vault Case"))

    # 1. MCP dupin_archive_evidence with inline text
    arch_resp = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {
                "name": "dupin_archive_evidence",
                "arguments": {
                    "workspace_id": ws.id,
                    "url": "https://khoaduoc.pnt.edu.vn/vi/bai-viet-0013/tran-viet-hung",
                    "title": "Hồ sơ Khoa Dược PNTU",
                    "content": "PGS.TS.DS Trần Việt Hùng - Viện trưởng Viện Kiểm nghiệm thuốc TP.HCM",
                },
            },
        },
        store,
    )
    arch_data = json.loads(arch_resp["result"]["content"][0]["text"])
    assert arch_data["ok"] is True
    snap = arch_data["snapshot"]
    assert len(snap["content_sha256"]) == 64

    # Deduplication on identical URL + bytes
    vault = EvidenceVault(db_file)
    dup = vault.archive_bytes(
        ws.id,
        "https://khoaduoc.pnt.edu.vn/vi/bai-viet-0013/tran-viet-hung",
        b"PGS.TS.DS Tr\xe1\xba\xa7n Vi\xe1\xbb\x87t H\xc3\xb9ng - Vi\xe1\xbb\x87n tr\xc6\xb0\xe1\xbb\x9fng Vi\xe1\xbb\x87n Ki\xe1\xbb\x83m nghi\xe1\xbb\x87m thu\xe1\xbb\x91c TP.HCM",
        mime_type="text/plain; charset=utf-8",
        title="Hồ sơ Khoa Dược PNTU",
    )
    assert dup["id"] == snap["id"]
    assert dup["deduplicated"] is True

    # 2. REST list + serve archived file + inline archive endpoint
    monkeypatch.setattr(main_mod, "store", store)
    client = TestClient(main_mod.app)
    r_list = client.get(f"/api/workspaces/{ws.id}/evidence")
    assert r_list.status_code == 200
    assert r_list.json()["count"] == 1

    r_file = client.get(snap["view_url"])
    assert r_file.status_code == 200
    assert "Trần Việt Hùng" in r_file.text

    bad_file = client.get("/api/evidence/file/..%2Fsecret")
    assert bad_file.status_code in (400, 404)


@pytest.mark.asyncio
async def test_live_sse_event_hub_publishes_on_mcp_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.core.live_events as live_mod

    hub = LiveEventHub()
    monkeypatch.setattr(live_mod, "live_event_hub", hub)

    store = GraphStore(tmp_path / "sse_test.db")
    ws = store.create_workspace(WorkspaceCreate(name="SSE Live Case"))

    gen = hub.stream(workspace_id=ws.id, keepalive_seconds=1.0)
    first_chunk = await asyncio.wait_for(gen.__anext__(), timeout=2.0)
    assert "event: connected" in first_chunk

    await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 30,
            "method": "tools/call",
            "params": {
                "name": "dupin_save_dossier",
                "arguments": {
                    "workspace_id": ws.id,
                    "items": [{"field_key": "MST", "field_value": "[SỰ THẬT] 0312567933"}],
                },
            },
        },
        store,
    )

    chunks = [
        await asyncio.wait_for(gen.__anext__(), timeout=2.0),
        await asyncio.wait_for(gen.__anext__(), timeout=2.0),
    ]
    await gen.aclose()
    combined = "\n".join(chunks)
    assert "event: dossier_updated" in combined
    assert "event: mcp_tool_called" in combined
