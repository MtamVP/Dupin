"""Unit & integration tests for Dupin v3 Phase 3: Zero Cloud-AI (Local Engine) strict outbound guard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.connectors.document_reader import scan_roster_portal_page
from app.connectors.web_search import WebSearchConnector
from app.core.graph_store import GraphStore
from app.core.key_pool import APIKeyCreate, IntegrationStore, LocalHostConfig, is_zero_cloud_ai_mode
from app.pipeline.layer1_intake import run_layer1_intake
from app.pipeline.layer5_synthesis import run_layer5_synthesis


def test_is_zero_cloud_ai_mode_helper() -> None:
    assert is_zero_cloud_ai_mode("local_only") is True
    assert is_zero_cloud_ai_mode("ollama_local") is True
    assert is_zero_cloud_ai_mode("metasearch_only") is True
    assert is_zero_cloud_ai_mode("auto") is False
    assert is_zero_cloud_ai_mode("gemini_pool") is False


@pytest.mark.asyncio
async def test_local_only_blocks_serper_and_gemini_cloud_100_percent(tmp_path: Path, monkeypatch) -> None:
    """When active_mode='local_only', ZERO outbound requests may reach serper.dev or generativelanguage.googleapis.com."""
    db_path = tmp_path / "zero_cloud.db"
    store = GraphStore(db_path)
    int_store = IntegrationStore(db_path)

    # Even when valid Serper + Gemini keys ARE stored in the vault, local_only must strictly block them!
    int_store.add_key(APIKeyCreate(name="serper-key", provider="serper", api_key="serper-secret-test"))
    int_store.add_key(APIKeyCreate(name="gemini-key", provider="gemini", api_key="gemini-secret-test"))
    int_store.save_local_config(
        LocalHostConfig(
            active_mode="local_only",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="gemma3:4b",
            searxng_url="http://127.0.0.1:8888",
        )
    )

    cloud_calls: list[str] = []

    async def fail_if_serper_called(self: Any, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        cloud_calls.append("serper.dev")
        raise AssertionError("Serper.dev MUST NOT be called in local_only mode!")

    async def fail_if_gemini_called(self: Any, *args: Any, **kwargs: Any) -> Any:
        cloud_calls.append("generativelanguage.googleapis.com")
        raise AssertionError("Gemini Cloud API MUST NOT be called in local_only mode!")

    async def fake_searxng(self: Any, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"title": "Local SearXNG hit", "url": "https://local.example.edu.vn/1", "snippet": "Trần Gia Mẫu"}]

    monkeypatch.setattr(WebSearchConnector, "_search_serper", fail_if_serper_called)
    monkeypatch.setattr(WebSearchConnector, "_search_searxng", fake_searxng)
    monkeypatch.setattr("app.core.llm_provider.GeminiProvider.analyze_image_and_text", fail_if_gemini_called)
    monkeypatch.setattr("app.core.llm_provider.GeminiProvider.generate", fail_if_gemini_called)
    monkeypatch.setattr("app.core.llm_provider.GeminiProvider.generate_with_google_search", fail_if_gemini_called)

    # 1. WebSearchConnector must skip Serper and use local SearXNG
    ws_conn = WebSearchConnector(db_path)
    doc = await ws_conn.collect("Trần Gia Mẫu 2007", max_results=5)
    assert "serper" not in (doc.metadata.get("engines_used") or [])
    assert cloud_calls == []

    # 2. scan_roster_portal_page must NOT call Gemini Cloud Vision in local_only mode
    def portal_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/portal"):
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text='<html><body><img src="https://school.example.edu.vn/uploadimages/news/12a10.png" /></body></html>',
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"\x89PNG" + b"0" * 5000)

    async with httpx.AsyncClient(transport=httpx.MockTransport(portal_handler)) as mock_c:
        scan_res = await scan_roster_portal_page(
            "https://school.example.edu.vn/portal",
            ["Trần Gia Mẫu"],
            birth_year=2007,
            db_path=db_path,
            client=mock_c,
        )
    assert scan_res["ok"] is True
    assert cloud_calls == []

    # 3. Layer 1 Vision intake with uploaded image must skip Gemini Cloud and route to local Ollama
    ollama_called = {"ok": False}

    async def fake_ollama_vision(self: Any, *args: Any, **kwargs: Any) -> str:
        ollama_called["ok"] = True
        return "Họ và tên: Trần Gia Mẫu"

    monkeypatch.setattr("app.core.llm_provider.OllamaProvider.analyze_image_and_text", fake_ollama_vision)
    from app.core.schemas import WorkspaceCreate

    ws = store.create_workspace(WorkspaceCreate(name="Zero Cloud Test"))
    ctx = await run_layer1_intake(
        store=store,
        workspace_id=ws.id,
        prompt="Trần Gia Mẫu",
        image_b64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        image_mime="image/png",
    )
    assert ollama_called["ok"] is True
    assert "Trần Gia Mẫu" in ctx.vision_extracted_text
    assert cloud_calls == []
