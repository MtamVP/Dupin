"""FastAPI entry point for Stalker++ local OSINT workbench (Phases 1, 2, 3 & 4)."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from typing import Any, Optional

import networkx as nx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.agents.blackboard import InvestigationBlackboard
from app.agents.chat_orchestrator import handle_chat_turn
from app.agents.critic import CriticVerifierAgent, TimelineAuditReport
from app.agents.planner import PlannerAgent
from app.agents.playbooks import InvestigationPlaybook, PlaybookRegistry
from app.agents.resolver import EntityResolutionAgent, ResolutionReport
from app.config import settings
from app.connectors.base import CollectedDocument
from app.connectors.document_reader import fetch_and_inspect_document
from app.connectors.github_api import GitHubPublicConnector
from app.connectors.web_fetcher import PublicWebFetcher, ingest_manual_snippet
from app.connectors.web_search import DorkRequest, generate_smart_dorks, test_searxng_connection
from app.core.exporters import (
    build_export_filename,
    collect_verified_dossier_deep_excerpts,
    export_obsidian_markdown,
    export_stix_bundle,
    export_verified_docx,
    export_verified_html,
    export_verified_pdf,
    export_verified_xlsx,
    redact_pii,
)
from app.core.fingerprints import (
    extract_handle_fingerprint,
    handle_pattern_similarity,
    stylometry_similarity,
)
from app.core.graph_analytics import analyze_communities_and_bridges, predict_hidden_links
from app.core.graph_store import GraphStore
from app.core.key_pool import APIKeyCreate, IntegrationStore, LocalHostConfig
from app.core.normalizer import (
    generate_name_variants,
    normalize_org_or_location,
    normalize_text,
    phonetic_vietnamese_key,
    strip_vietnamese_accents,
)
from app.core.schemas import (
    Edge,
    EdgeCreate,
    EdgeStatusUpdate,
    GraphSnapshot,
    Node,
    NodeCreate,
    Workspace,
    WorkspaceCreate,
)
from app.evaluation.benchmark_thesis import run_thesis_benchmark
from app.mcp_server import get_recent_mcp_activity, handle_mcp_request, run_reader_and_critic_pipeline
from app.plugins.registry import PluginRegistry
from app.ui_workbench import WORKBENCH_HTML

app = FastAPI(title=settings.app_name, version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ],
    allow_origin_regex=r"^(chrome-extension|moz-extension|edge-extension)://.*$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST_DIR = REPO_ROOT / "frontend" / "dist"
store = GraphStore(settings.db_path)
playbook_registry = PlaybookRegistry()
plugin_registry = PluginRegistry(extra_plugin_dir=REPO_ROOT / "plugins")


class DocumentInspectRequest(BaseModel):
    url: str = Field(..., min_length=8)
    target_terms: list[str] = Field(default_factory=list)


class UsernameScanRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=60)
    target_hints: list[str] = Field(default_factory=list)
    sites: Optional[list[str]] = None
    tags: Optional[list[str]] = None
    recursive_depth: int = Field(default=1, ge=1, le=2)


class PhoneAnalyzeRequest(BaseModel):
    phone: str = Field(..., min_length=8, max_length=30)
    name_hint: str = ""


class DomainEmailReconRequest(BaseModel):
    domain: str = ""
    email: str = ""
    full_name: str = ""


class EventBusRunRequest(BaseModel):
    events: list[dict[str, Any]]
    target_name: str = ""
    target_hints: list[str] = Field(default_factory=list)
    max_hops: int = Field(default=2, ge=1, le=3)


class BrowserClipRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=240)
    url: str = Field(..., min_length=5)
    selected_text: str = Field(..., min_length=1)
    field_key: str = "Browser Clip"
    pin_to_dossier: bool = True
    analyze_with_agent: bool = False


class NormalizeRequest(BaseModel):
    text: str
    is_person_name: bool = True


class GitHubCollectRequest(BaseModel):
    username: str = Field(..., min_length=1)
    attach_to_person_label: str = ""


class WebPageCollectRequest(BaseModel):
    url: str = Field(..., min_length=5)
    attach_to_person_label: str = ""


class SnippetCollectRequest(BaseModel):
    target_label: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    source_url: str = "manual://human-analyst"
    title: str = "Human-Assisted Snippet"


class AgentAnalyzeRequest(BaseModel):
    subject_label: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    source_url: str = "manual://analyst-pipeline"


class EntityResolveRequest(BaseModel):
    node_a_id: str
    node_b_id: str


class StylometryCompareRequest(BaseModel):
    text_a: str = ""
    text_b: str = ""
    handle_a: str = ""
    handle_b: str = ""


class StartInvestigationRequest(BaseModel):
    target_name: str = Field(..., min_length=1)
    playbook_id: str = "vietnam_student_alumni"
    aliases: list[str] = Field(default_factory=list)
    organizations: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    negative_keywords: list[str] = Field(default_factory=list)


class MCTSStepRequest(BaseModel):
    hypothesis_id: Optional[str] = None
    collected_texts: list[dict[str, str]] = Field(default_factory=list)
    auto_fetch_live: bool = True
    use_llm: bool = False
    max_depth: int = Field(3, ge=1, le=6)


class ChatInvestigateRequest(BaseModel):
    prompt: str = ""
    live_search: bool = True
    deep_mode: bool = True
    use_llm: bool = False
    model_override: Optional[str] = None
    image_b64: Optional[str] = None
    image_mime: str = "image/png"
    geo_point: Optional[dict[str, Any]] = None
    attached_file_text: Optional[str] = None


class LocalFileExtractRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=260)
    content_b64: str = Field(..., min_length=1)


class DossierItemCreate(BaseModel):
    category: str = "general"
    field_key: str = Field(..., min_length=1, max_length=120)
    field_value: str = Field(..., min_length=1)
    source_url: str = ""
    note: str = ""
    subject_name: str = ""
    subject_relation: str = ""


class DossierItemUpdate(BaseModel):
    category: Optional[str] = None
    field_key: Optional[str] = None
    field_value: Optional[str] = None
    source_url: Optional[str] = None
    note: Optional[str] = None
    subject_name: Optional[str] = None
    subject_relation: Optional[str] = None


class SourceFeedbackRequest(BaseModel):
    source_url: str = Field(..., min_length=1)
    verdict: str = Field("REJECTED", pattern="^(REJECTED|CONFIRMED)$")
    title: str = ""


class WorkspaceRenameRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    pinned: Optional[bool] = None


class WorkspacePinRequest(BaseModel):
    pinned: bool


class LLMSettingsUpdate(BaseModel):
    llm_provider: str = Field(..., pattern="^(ollama|gemini|openai|none)$")
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    ollama_model: Optional[str] = None


class KeyToggleRequest(BaseModel):
    enabled: bool


def _integration_store() -> IntegrationStore:
    return IntegrationStore(store.db_path)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "llm_provider": settings.llm_provider}


@app.get("/api/integrations/local", response_model=LocalHostConfig)
def get_local_host_config() -> LocalHostConfig:
    return _integration_store().get_local_config()


@app.post("/api/integrations/local", response_model=LocalHostConfig)
def save_local_host_config(payload: LocalHostConfig) -> LocalHostConfig:
    saved = _integration_store().save_local_config(payload)
    settings.ollama_base_url = saved.ollama_base_url
    settings.ollama_model = saved.ollama_model
    return saved


@app.get("/api/integrations/ollama/models")
async def list_local_ollama_models(base_url: Optional[str] = None) -> dict[str, Any]:
    import httpx

    target_url = (base_url or _integration_store().get_local_config().ollama_base_url).rstrip("/")
    candidates = [target_url]
    if "localhost" in target_url or "127.0.0.1" in target_url:
        docker_host = target_url.replace("localhost", "host.docker.internal").replace(
            "127.0.0.1", "host.docker.internal"
        )
        if docker_host not in candidates:
            candidates.append(docker_host)

    last_err = ""
    for cand in candidates:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(f"{cand}/api/tags")
                resp.raise_for_status()
                models = [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
                return {"reachable": True, "base_url": cand, "models": models}
        except Exception as exc:
            last_err = str(exc)
            continue
    return {"reachable": False, "base_url": target_url, "models": [], "error": last_err}


@app.get("/api/integrations/searxng/test")
async def test_local_searxng(base_url: Optional[str] = None) -> dict[str, Any]:
    """Probe local/self-hosted SearXNG JSON API readiness (used in parallel with ddgs)."""
    cfg = _integration_store().get_local_config()
    target_url = (base_url if base_url is not None else cfg.searxng_url).strip() or "http://localhost:8888"
    return await test_searxng_connection(target_url)


@app.get("/api/integrations/keys")
def list_api_keys(provider: Optional[str] = None) -> dict[str, Any]:
    return {"keys": _integration_store().list_keys(provider=provider)}


@app.post("/api/integrations/keys", status_code=201)
def add_api_key(payload: APIKeyCreate) -> dict[str, Any]:
    return _integration_store().add_key(payload)


@app.patch("/api/integrations/keys/{key_id}")
def toggle_api_key(key_id: str, payload: KeyToggleRequest) -> dict[str, Any]:
    updated = _integration_store().toggle_key(key_id, payload.enabled)
    if not updated:
        raise HTTPException(status_code=404, detail="API key not found")
    return updated


@app.delete("/api/integrations/keys/{key_id}")
def delete_api_key(key_id: str) -> dict[str, Any]:
    if not _integration_store().delete_key(key_id):
        raise HTTPException(status_code=404, detail="API key not found")
    return {"deleted": True, "id": key_id}


@app.get("/api/integrations/mcp-config")
def get_mcp_agent_configs() -> dict[str, Any]:
    """Generate ready-to-copy MCP configuration snippets for Antigravity, Claude Code, and Codex/Cursor."""
    backend_dir = str((REPO_ROOT / "backend").resolve())
    python_exe = str((REPO_ROOT / "backend" / ".venv" / "Scripts" / "python.exe").resolve())
    http_url = "http://127.0.0.1:8000/api/mcp"

    antigravity_json = {
        "mcpServers": {
            "stalker-pp": {
                "command": python_exe,
                "args": ["-m", "app.mcp_server"],
                "cwd": backend_dir,
            }
        }
    }
    claude_code_cmd = (
        f'claude mcp add stalker-pp -- "{python_exe}" -m app.mcp_server'
    )
    codex_cursor_json = {
        "mcpServers": {
            "stalker-pp-http": {
                "url": http_url,
                "transport": "http",
            }
        }
    }
    return {
        "http_endpoint": http_url,
        "stdio_command": f'"{python_exe}" -m app.mcp_server',
        "cwd": backend_dir,
        "antigravity_config": json.dumps(antigravity_json, indent=2),
        "claude_code_cli": claude_code_cmd,
        "codex_cursor_config": json.dumps(codex_cursor_json, indent=2),
    }


@app.get("/api/settings/llm")
def get_llm_settings() -> dict[str, Any]:
    return {
        "llm_provider": settings.llm_provider,
        "gemini_model": settings.gemini_model,
        "has_gemini_key": bool(settings.gemini_api_key),
        "ollama_model": settings.ollama_model,
    }


@app.post("/api/settings/llm")
def update_llm_settings(payload: LLMSettingsUpdate) -> dict[str, Any]:
    settings.llm_provider = payload.llm_provider  # type: ignore[assignment]
    if payload.gemini_api_key is not None and payload.gemini_api_key.strip():
        settings.gemini_api_key = payload.gemini_api_key.strip()
    if payload.gemini_model and payload.gemini_model.strip():
        settings.gemini_model = payload.gemini_model.strip()
    if payload.ollama_model and payload.ollama_model.strip():
        settings.ollama_model = payload.ollama_model.strip()
    return get_llm_settings()


@app.post("/api/workspaces", response_model=Workspace, status_code=201)
def create_workspace(payload: WorkspaceCreate) -> Workspace:
    return store.create_workspace(payload)


@app.get("/api/workspaces", response_model=list[Workspace])
def list_workspaces() -> list[Workspace]:
    return store.list_workspaces()


@app.patch("/api/workspaces/{workspace_id}", response_model=Workspace)
def rename_workspace(workspace_id: str, payload: WorkspaceRenameRequest) -> Workspace:
    updated: Optional[Workspace] = None
    if payload.name is not None:
        updated = store.rename_workspace(workspace_id, payload.name)
    if payload.pinned is not None:
        updated = store.pin_workspace(workspace_id, payload.pinned)
    if not updated:
        updated = store.get_workspace(workspace_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return updated


@app.patch("/api/workspaces/{workspace_id}/pin", response_model=Workspace)
def pin_workspace(workspace_id: str, payload: WorkspacePinRequest) -> Workspace:
    updated = store.pin_workspace(workspace_id, payload.pinned)
    if not updated:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return updated


@app.delete("/api/workspaces/{workspace_id}")
def delete_workspace(workspace_id: str) -> dict[str, Any]:
    deleted = store.delete_workspace(workspace_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"deleted": True, "id": workspace_id}


@app.post("/api/workspaces/{workspace_id}/nodes", response_model=Node, status_code=201)
def upsert_node(workspace_id: str, payload: NodeCreate) -> Node:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return store.upsert_node(workspace_id, payload)


@app.post("/api/workspaces/{workspace_id}/edges", response_model=Edge, status_code=201)
def create_edge(workspace_id: str, payload: EdgeCreate) -> Edge:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    if not store.get_node(payload.source_id) or not store.get_node(payload.target_id):
        raise HTTPException(status_code=404, detail="Source or target node not found")
    return store.add_edge(workspace_id, payload)


@app.patch("/api/edges/{edge_id}/status", response_model=Edge)
def update_edge_status(edge_id: str, payload: EdgeStatusUpdate) -> Edge:
    edge = store.update_edge_status(edge_id, payload)
    if not edge:
        raise HTTPException(status_code=404, detail="Edge not found")
    return edge


class EdgePatchRequest(BaseModel):
    status: Optional[str] = None
    confidence: Optional[float] = None
    evidence_quote: Optional[str] = None
    source_url: Optional[str] = None


@app.patch("/api/edges/{edge_id}", response_model=Edge)
def patch_edge_endpoint(edge_id: str, payload: EdgePatchRequest) -> Edge:
    from app.core.live_events import live_event_hub

    edge = store.update_edge(
        edge_id,
        status=payload.status,
        confidence=payload.confidence,
        evidence_quote=payload.evidence_quote,
        source_url=payload.source_url,
    )
    if not edge:
        raise HTTPException(status_code=404, detail="Edge not found")
    live_event_hub.publish(
        "graph_updated",
        {"workspace_id": edge.workspace_id, "edge_id": edge.id, "status": edge.status},
        workspace_id=edge.workspace_id,
    )
    return edge


@app.get("/api/workspaces/{workspace_id}/graph/intelligence")
def workspace_graph_intelligence(
    workspace_id: str,
    scope: str = Query("workspace"),
    top_k_links: int = Query(12, ge=1, le=40),
) -> dict[str, Any]:
    from app.core.graph_analytics import build_agent_graph_intelligence

    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return build_agent_graph_intelligence(store, workspace_id, scope=scope, top_k_links=top_k_links)


@app.delete("/api/nodes/{node_id}")
def delete_node_endpoint(node_id: str) -> dict[str, Any]:
    if not store.delete_node(node_id):
        raise HTTPException(status_code=404, detail="Node not found")
    return {"deleted": True, "id": node_id}


@app.delete("/api/nodes/{node_id}/claims")
def delete_node_claim_endpoint(
    node_id: str,
    key: str = Query(..., min_length=1),
    value: str = Query(..., min_length=1),
) -> Node:
    updated = store.delete_node_claim(node_id, key, value)
    if not updated:
        raise HTTPException(status_code=404, detail="Node not found")
    return updated


@app.delete("/api/edges/{edge_id}")
def delete_edge_endpoint(edge_id: str) -> dict[str, Any]:
    if not store.delete_edge(edge_id):
        raise HTTPException(status_code=404, detail="Edge not found")
    return {"deleted": True, "id": edge_id}


@app.get("/api/workspaces/{workspace_id}/graph", response_model=GraphSnapshot)
def get_graph(workspace_id: str) -> GraphSnapshot:
    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return snapshot


@app.get("/api/workspaces/{workspace_id}/paths")
def find_paths(
    workspace_id: str,
    source_id: str = Query(...),
    target_id: str = Query(...),
    max_hops: int = Query(5, ge=1, le=8),
) -> dict[str, list[list[str]]]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"paths": store.find_paths(workspace_id, source_id, target_id, max_hops=max_hops)}


@app.get("/api/workspaces/{workspace_id}/search")
def search_candidates(
    workspace_id: str,
    q: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=50),
) -> dict[str, list[dict[str, Any]]]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"results": store.search_candidates(workspace_id, q, limit=limit)}


@app.get("/api/workspaces/{workspace_id}/pivots")
def suggest_pivots(
    workspace_id: str,
    top_k: int = Query(5, ge=1, le=20),
) -> dict[str, list[dict[str, Any]]]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"pivots": store.suggest_pivots(workspace_id, top_k=top_k)}


@app.post("/api/tools/normalize")
def normalize_tool(payload: NormalizeRequest) -> dict[str, object]:
    return {
        "normalized": normalize_text(payload.text),
        "phonetic_key": phonetic_vietnamese_key(payload.text),
        "org_location_expanded": normalize_org_or_location(payload.text),
        "name_variants": generate_name_variants(payload.text) if payload.is_person_name else [],
    }


@app.post("/api/tools/stylometry")
def stylometry_tool(payload: StylometryCompareRequest) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if payload.text_a and payload.text_b:
        result["stylometry"] = stylometry_similarity(payload.text_a, payload.text_b)
    if payload.handle_a and payload.handle_b:
        result["handle_similarity"] = handle_pattern_similarity(payload.handle_a, payload.handle_b)
        result["handle_a_fp"] = extract_handle_fingerprint(payload.handle_a)
        result["handle_b_fp"] = extract_handle_fingerprint(payload.handle_b)
    return result


# --- Phase 2: Public Connectors ---


@app.post("/api/dorks/generate")
def generate_dorks_endpoint(payload: DorkRequest) -> dict[str, list[dict[str, str]]]:
    return {"dorks": generate_smart_dorks(payload)}


@app.post("/api/workspaces/{workspace_id}/collect/github", response_model=CollectedDocument)
async def collect_github(workspace_id: str, payload: GitHubCollectRequest) -> CollectedDocument:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    connector = GitHubPublicConnector(store.db_path, timeout=settings.http_timeout_seconds)
    doc = await connector.collect(payload.username)
    if not doc.is_soft_404:
        alias_node = store.upsert_node(
            workspace_id,
            NodeCreate(type="Alias", label=payload.username, claims=doc.claims, confidence=0.8),
        )
        if payload.attach_to_person_label:
            person = store.upsert_node(
                workspace_id,
                NodeCreate(type="Person", label=payload.attach_to_person_label, confidence=0.7),
            )
            store.add_edge(
                workspace_id,
                EdgeCreate(
                    source_id=person.id,
                    target_id=alias_node.id,
                    relation="OWNS_ACCOUNT",
                    confidence=0.85,
                    status="HYPOTHESIS",
                    evidence_quote=doc.title,
                    source_url=doc.url,
                ),
            )
    return doc


@app.post("/api/workspaces/{workspace_id}/collect/webpage", response_model=CollectedDocument)
async def collect_webpage(workspace_id: str, payload: WebPageCollectRequest) -> CollectedDocument:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    fetcher = PublicWebFetcher(store.db_path, timeout=settings.http_timeout_seconds)
    doc = await fetcher.collect(payload.url)
    if not doc.is_soft_404 and payload.attach_to_person_label:
        store.upsert_node(
            workspace_id,
            NodeCreate(
                type="Person",
                label=payload.attach_to_person_label,
                claims=doc.claims,
                confidence=0.65,
            ),
        )
    return doc


@app.post("/api/workspaces/{workspace_id}/collect/snippet")
def collect_manual_snippet(workspace_id: str, payload: SnippetCollectRequest) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    doc = ingest_manual_snippet(payload.text, payload.source_url, payload.title)
    node = store.upsert_node(
        workspace_id,
        NodeCreate(type="Person", label=payload.target_label, claims=doc.claims, confidence=0.65),
    )
    return {"document": doc, "updated_node": node}


# --- Phase 3: Multi-Agent Reader, Entity Resolver & Critic/Timeline Verifier ---


@app.post("/api/workspaces/{workspace_id}/agents/analyze-text")
async def analyze_text_pipeline(workspace_id: str, payload: AgentAnalyzeRequest) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return await run_reader_and_critic_pipeline(
        store=store,
        workspace_id=workspace_id,
        subject_label=payload.subject_label,
        text=payload.text,
        source_url=payload.source_url,
    )


@app.post("/api/workspaces/{workspace_id}/agents/resolve", response_model=ResolutionReport)
def resolve_entities_endpoint(workspace_id: str, payload: EntityResolveRequest) -> ResolutionReport:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    na = store.get_node(payload.node_a_id)
    nb = store.get_node(payload.node_b_id)
    if not na or not nb:
        raise HTTPException(status_code=404, detail="One or both nodes not found")
    return EntityResolutionAgent().compare_nodes(na, nb)


@app.get("/api/workspaces/{workspace_id}/nodes/{node_id}/timeline", response_model=TimelineAuditReport)
def get_node_timeline(workspace_id: str, node_id: str) -> TimelineAuditReport:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    node = store.get_node(node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    return CriticVerifierAgent().reconstruct_and_audit_timeline(node)


# --- Phase 4: MCTS Planner, Playbooks, Blackboard, Link Prediction & GEXF Export ---


@app.get("/api/playbooks", response_model=list[InvestigationPlaybook])
def list_playbooks() -> list[InvestigationPlaybook]:
    return playbook_registry.list_playbooks()


@app.post("/api/playbooks", response_model=InvestigationPlaybook, status_code=201)
def register_custom_playbook(payload: InvestigationPlaybook) -> InvestigationPlaybook:
    return playbook_registry.register_playbook(payload)


@app.get("/api/playbooks/{playbook_id}", response_model=InvestigationPlaybook)
def get_playbook_detail(playbook_id: str) -> InvestigationPlaybook:
    pb = playbook_registry.get_playbook_or_none(playbook_id)
    if not pb:
        raise HTTPException(status_code=404, detail="Playbook not found")
    return pb


@app.get("/api/workspaces/{workspace_id}/messages")
def get_workspace_messages(workspace_id: str) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"messages": store.list_chat_messages(workspace_id)}


@app.get("/api/workspaces/{workspace_id}/dossier")
def list_dossier(workspace_id: str) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"items": store.list_dossier_items(workspace_id)}


@app.post("/api/workspaces/{workspace_id}/dossier", status_code=201)
def add_dossier(workspace_id: str, payload: DossierItemCreate) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return store.add_dossier_item(
        workspace_id=workspace_id,
        field_key=payload.field_key,
        field_value=payload.field_value,
        category=payload.category,
        source_url=payload.source_url,
        note=payload.note,
        subject_name=payload.subject_name,
        subject_relation=payload.subject_relation,
    )


@app.patch("/api/dossier/{item_id}")
def update_dossier(item_id: str, payload: DossierItemUpdate) -> dict[str, Any]:
    updated = store.update_dossier_item(
        item_id=item_id,
        field_key=payload.field_key,
        field_value=payload.field_value,
        category=payload.category,
        source_url=payload.source_url,
        note=payload.note,
        subject_name=payload.subject_name,
        subject_relation=payload.subject_relation,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Dossier item not found")
    return updated


@app.delete("/api/dossier/{item_id}")
def delete_dossier(item_id: str) -> dict[str, Any]:
    if not store.delete_dossier_item(item_id):
        raise HTTPException(status_code=404, detail="Dossier item not found")
    return {"deleted": True, "id": item_id}


@app.get("/api/workspaces/{workspace_id}/source-feedback")
def list_source_feedback(workspace_id: str) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {"items": store.list_source_feedback(workspace_id)}


@app.post("/api/workspaces/{workspace_id}/source-feedback", status_code=201)
def add_source_feedback(workspace_id: str, payload: SourceFeedbackRequest) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return store.add_source_feedback(
        workspace_id=workspace_id,
        source_url=payload.source_url,
        verdict=payload.verdict,
        title=payload.title,
    )


@app.delete("/api/workspaces/{workspace_id}/source-feedback")
def remove_source_feedback(workspace_id: str, source_url: str = Query(..., min_length=1)) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    deleted = store.delete_source_feedback(workspace_id, source_url)
    return {"deleted": deleted, "source_url": source_url}


@app.post("/api/workspaces/{workspace_id}/chat")
async def chat_investigate(workspace_id: str, payload: ChatInvestigateRequest) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    has_multimodal = bool(payload.image_b64 or (payload.attached_file_text and payload.attached_file_text.strip()) or payload.geo_point)
    if not payload.prompt.strip() and not has_multimodal:
        raise HTTPException(status_code=422, detail="Prompt must not be blank")
    effective_prompt = payload.prompt.strip() or "Phân tích dữ liệu đa phương thức đính kèm (Ảnh / Tài liệu / Tọa độ) và truy vết mục tiêu"
    return await handle_chat_turn(
        store=store,
        workspace_id=workspace_id,
        prompt=effective_prompt,
        live_search=payload.live_search,
        deep_mode=payload.deep_mode,
        use_llm=payload.use_llm,
        model_override=payload.model_override,
        image_b64=payload.image_b64,
        image_mime=payload.image_mime,
        geo_point=payload.geo_point,
        attached_file_text=payload.attached_file_text,
        playbook_registry=playbook_registry,
    )


@app.post("/api/workspaces/{workspace_id}/chat/stream")
async def chat_investigate_stream(workspace_id: str, payload: ChatInvestigateRequest) -> StreamingResponse:
    """Server-Sent Events (SSE) streaming endpoint for real-time AI Agent progress & output."""
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    has_multimodal = bool(payload.image_b64 or (payload.attached_file_text and payload.attached_file_text.strip()) or payload.geo_point)
    if not payload.prompt.strip() and not has_multimodal:
        raise HTTPException(status_code=422, detail="Prompt must not be blank")
    effective_prompt = payload.prompt.strip() or "Phân tích dữ liệu đa phương thức đính kèm (Ảnh / Tài liệu / Tọa độ) và truy vết mục tiêu"

    async def event_gen():
        def _sse(event_type: str, data: dict[str, Any]) -> str:
            return f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        yield _sse("status", {"step": "Đang nạp Hồ sơ đã xác nhận & giải mã Khóa chính (MSSV/Email/Tọa độ)..."})
        yield _sse("status", {"step": f"Đang kích hoạt 5-Layer Concentric Pipeline ({payload.model_override or settings.gemini_model})..."})

        try:
            result = await handle_chat_turn(
                store=store,
                workspace_id=workspace_id,
                prompt=effective_prompt,
                live_search=payload.live_search,
                deep_mode=payload.deep_mode,
                use_llm=payload.use_llm,
                model_override=payload.model_override,
                image_b64=payload.image_b64,
                image_mime=payload.image_mime,
                geo_point=payload.geo_point,
                attached_file_text=payload.attached_file_text,
                playbook_registry=playbook_registry,
            )
            for st in result.get("reasoning_steps", [])[-4:]:
                yield _sse("step", {"agent": st.get("agent"), "action": st.get("action"), "detail": st.get("detail")})
            yield _sse("done", result)
        except Exception as exc:
            yield _sse("error", {"error": f"{type(exc).__name__}: {str(exc)[:240]}"})

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.post("/api/workspaces/{workspace_id}/investigations", status_code=201)
def start_investigation(
    workspace_id: str, payload: StartInvestigationRequest
) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    planner = PlannerAgent(store=store, playbook_registry=playbook_registry)
    bb = planner.initialize_blackboard(
        workspace_id=workspace_id,
        target_name=payload.target_name,
        playbook_id=payload.playbook_id,
        aliases=payload.aliases,
        organizations=payload.organizations,
        locations=payload.locations,
        keywords=payload.keywords,
        negative_keywords=payload.negative_keywords,
    )
    store.save_blackboard(bb)
    return bb.model_dump(mode="json")


@app.get("/api/workspaces/{workspace_id}/investigations")
def list_workspace_investigations(workspace_id: str) -> list[dict[str, Any]]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return store.list_blackboards(workspace_id)


@app.get("/api/investigations/{blackboard_id}")
def get_investigation_blackboard(blackboard_id: str) -> dict[str, Any]:
    raw = store.get_blackboard(blackboard_id)
    if not raw:
        raise HTTPException(status_code=404, detail="Investigation Blackboard not found")
    return raw


@app.post("/api/investigations/{blackboard_id}/step")
async def step_mcts_investigation(
    blackboard_id: str, payload: MCTSStepRequest
) -> dict[str, Any]:
    raw = store.get_blackboard(blackboard_id)
    if not raw:
        raise HTTPException(status_code=404, detail="Investigation Blackboard not found")
    bb = InvestigationBlackboard(**raw)
    planner = PlannerAgent(
        store=store, playbook_registry=playbook_registry, use_llm=payload.use_llm
    )

    h_id = payload.hypothesis_id
    if not h_id:
        selected = planner.select_next_hypothesis(bb)
        if not selected:
            store.save_blackboard(bb)
            return {"status": "COMPLETED", "message": "No more OPEN hypotheses in MCTS tree"}
        h_id = selected.id

    texts = payload.collected_texts
    if not texts and payload.auto_fetch_live:
        texts = await planner.collect_live_for_hypothesis(bb, bb.tree[h_id])

    step_result = await planner.evaluate_and_expand(
        bb=bb,
        hypothesis_id=h_id,
        collected_texts=texts,
        max_depth=payload.max_depth,
    )
    store.save_blackboard(bb)
    step_result["blackboard"] = bb.model_dump(mode="json")
    return step_result


@app.get("/api/workspaces/{workspace_id}/analytics")
def graph_network_analytics(
    workspace_id: str, top_k_links: int = Query(10, ge=1, le=50)
) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    g = store.to_networkx(workspace_id)
    return {
        "predicted_hidden_links": predict_hidden_links(g, top_k=top_k_links),
        "communities_and_bridges": analyze_communities_and_bridges(g),
        "recommended_pivots": store.suggest_pivots(workspace_id, top_k=5),
    }


@app.get("/api/workspaces/{workspace_id}/export/gexf", response_class=PlainTextResponse)
def export_graph_gexf(workspace_id: str) -> str:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    g = store.to_networkx(workspace_id)
    xml_lines = "\n".join(nx.generate_gexf(g))
    return xml_lines


@app.get("/api/workspaces/{workspace_id}/export/jsonl", response_class=PlainTextResponse)
def export_graph_jsonl(workspace_id: str) -> str:
    """Export workspace nodes & edges in JSONL format (Hugging Face / LLM dataset ready)."""
    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    lines: list[str] = []
    for n in snapshot.nodes:
        lines.append(json.dumps({"record_type": "node", **n.model_dump(mode="json")}, ensure_ascii=False))
    for e in snapshot.edges:
        lines.append(json.dumps({"record_type": "edge", **e.model_dump(mode="json")}, ensure_ascii=False))
    return "\n".join(lines)


@app.get("/api/workspaces/{workspace_id}/export/csv", response_class=PlainTextResponse)
def export_graph_csv(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(False, description="Export only user-verified dossier items and verified claims"),
) -> str:
    """Export workspace verified dossier, claims & edges as a flat CSV table with provenance for Excel / Pandas."""
    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    clean = redact_pii if redact else (lambda x: str(x or ""))
    dossier = store.list_dossier_items(workspace_id)
    verified_urls = {str(it.get("source_url") or "").strip().rstrip("/").lower() for it in dossier if it.get("source_url")}

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["record_type", "entity_or_source", "relation_or_key", "value_or_target", "polarity_or_status", "confidence", "source_url", "evidence_quote"]
    )
    for it in dossier:
        writer.writerow(
            [
                "verified_dossier",
                clean(snapshot.workspace.name),
                clean(it.get("field_key", "")),
                clean(it.get("field_value", "")),
                "VERIFIED",
                1.0,
                clean(it.get("source_url", "")),
                clean(it.get("note", "")),
            ]
        )
    node_labels = {n.id: n.label for n in snapshot.nodes}
    for n in snapshot.nodes:
        for c in n.claims:
            c_url_norm = str(c.source_url or "").strip().rstrip("/").lower()
            if verified_only and c_url_norm != "manual://user_verified" and (not c_url_norm or c_url_norm not in verified_urls):
                continue
            writer.writerow(
                [
                    "claim",
                    clean(n.label),
                    f"{c.category.value}:{c.key}",
                    clean(str(c.value)),
                    c.polarity,
                    c.confidence,
                    clean(c.source_url),
                    clean(c.evidence_quote),
                ]
            )
    if not verified_only:
        for e in snapshot.edges:
            writer.writerow(
                [
                    "edge",
                    clean(node_labels.get(e.source_id, e.source_id)),
                    e.relation,
                    clean(node_labels.get(e.target_id, e.target_id)),
                    e.status,
                    e.confidence,
                    clean(e.source_url),
                    clean(e.evidence_quote),
                ]
            )
    return buf.getvalue()


class PluginToggleRequest(BaseModel):
    enabled: bool = True


class PluginRunRequest(BaseModel):
    query: str = Field(..., min_length=1)
    event_type: str = ""
    workspace_id: str = ""
    target_terms: list[str] = Field(default_factory=list)


class EvidenceArchiveRequest(BaseModel):
    url: str = Field(..., min_length=4)
    title: str = ""
    content: Optional[str] = None


@app.get("/api/plugins")
async def list_plugins() -> dict[str, Any]:
    """List built-in and community OSINT plugins with live readiness health and enabled status."""
    items = await plugin_registry.list_with_health({"db_path": store.db_path})
    return {"plugins": items}


@app.patch("/api/plugins/{plugin_id}")
def toggle_plugin_state(plugin_id: str, payload: PluginToggleRequest) -> dict[str, Any]:
    if not plugin_registry.set_plugin_enabled(store.db_path, plugin_id, payload.enabled):
        raise HTTPException(status_code=404, detail="Plugin not found")
    return {"plugin_id": plugin_id, "enabled": bool(payload.enabled)}


@app.post("/api/plugins/{plugin_id}/run")
async def run_plugin_direct(plugin_id: str, payload: PluginRunRequest) -> dict[str, Any]:
    res = await plugin_registry.run_plugin(
        plugin_id,
        payload.query,
        context={
            "db_path": store.db_path,
            "workspace_id": payload.workspace_id,
            "target_terms": payload.target_terms,
        },
        event_type=payload.event_type,
    )
    if not res.get("ok") and "Unknown plugin" in str(res.get("error") or ""):
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.get("/api/events/stream")
async def stream_live_events(workspace_id: str = "") -> StreamingResponse:
    """Real-time SSE channel pushing live MCP calls, dossier updates, graph changes, and vault snapshots."""
    from app.core.live_events import live_event_hub

    return StreamingResponse(
        live_event_hub.stream(workspace_id=workspace_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/pipeline/architecture")
def get_pipeline_architecture() -> dict[str, Any]:
    """Inspect the 5-Layer Concentric OSINT Pipeline architecture & Sherlock/Maigret v2 manifest health."""
    from app.connectors.username_recon import SITE_HEALTH, validate_sites_manifest
    from app.pipeline import PIPELINE_ARCHITECTURE_SPEC

    return {
        "architecture": "5-layer-concentric-osint",
        "layers": PIPELINE_ARCHITECTURE_SPEC,
        "username_engine": {
            "manifest": validate_sites_manifest(),
            "circuit_breaker": SITE_HEALTH.status_snapshot(),
        },
    }


@app.post("/api/tools/inspect-document")
async def inspect_public_document(payload: DocumentInspectRequest) -> dict[str, Any]:
    """Download and extract target-matching rows from a public PDF or Excel (XLSX) file."""
    return await fetch_and_inspect_document(payload.url, payload.target_terms, db_path=store.db_path)


@app.post("/api/tools/extract-file")
async def extract_local_file_endpoint(payload: LocalFileExtractRequest) -> dict[str, Any]:
    """Extract searchable text and metadata from a locally uploaded PDF, Excel (XLSX), CSV, vCard (.vcf), or text file."""
    from app.connectors.multimodal_intake import extract_uploaded_file_text

    return extract_uploaded_file_text(payload.content_b64, payload.filename)


@app.post("/api/tools/extract-image-exif")
async def extract_local_image_exif_endpoint(payload: LocalFileExtractRequest) -> dict[str, Any]:
    """Extract local EXIF / GPS / camera metadata from an uploaded image in 0ms."""
    from app.connectors.multimodal_intake import extract_image_exif_metadata

    return extract_image_exif_metadata(payload.content_b64)


@app.post("/api/tools/scan-username")
async def scan_username_endpoint(payload: UsernameScanRequest) -> dict[str, Any]:
    """Sherlock/Maigret/Social-Analyzer v2 multi-platform public username scan with recursive depth-2 bio pivots."""
    from app.connectors.username_recon import scan_username_profiles

    return await scan_username_profiles(
        payload.username,
        target_hints=payload.target_hints,
        sites=payload.sites,
        tags=payload.tags,
        recursive_depth=payload.recursive_depth,
    )


@app.post("/api/tools/analyze-phone")
def analyze_phone_endpoint(payload: PhoneAnalyzeRequest) -> dict[str, Any]:
    """PhoneInfoga-inspired E.164 & Vietnamese carrier analyzer + multi-format dorks."""
    from app.connectors.phone_recon import analyze_phone_number

    return analyze_phone_number(payload.phone, name_hint=payload.name_hint)


@app.post("/api/tools/recon-domain-email")
async def recon_domain_email_endpoint(payload: DomainEmailReconRequest) -> dict[str, Any]:
    """theHarvester/Amass passive DNS (DoH), RDAP/crt.sh, Gravatar & OpenPGP public identity recon."""
    from app.connectors.domain_email_recon import (
        infer_corporate_email_patterns,
        inspect_public_email_crypto_identity,
        run_full_passive_domain_recon,
    )

    out: dict[str, Any] = {}
    dom = payload.domain.strip()
    em = payload.email.strip()
    if em:
        out["email_identity"] = await inspect_public_email_crypto_identity(em)
        if not dom and "@" in em:
            dom = em.split("@")[-1]
    if dom:
        out["domain_recon"] = await run_full_passive_domain_recon(dom)
        if payload.full_name.strip():
            out["inferred_email_patterns"] = infer_corporate_email_patterns(payload.full_name, dom)
    return out


@app.post("/api/tools/event-bus")
async def run_event_bus_endpoint(payload: EventBusRunRequest) -> dict[str, Any]:
    """SpiderFoot-style multi-hop Event-Driven Plugin Bus runner."""
    from app.plugins.base import OSINTEvent

    seeds = [OSINTEvent(**e) for e in payload.events]
    bus = plugin_registry.create_event_bus(db_path=store.db_path)
    return await bus.run(
        seed_events=seeds,
        context={"target_name": payload.target_name, "target_hints": payload.target_hints},
        max_hops=payload.max_hops,
    )


@app.post("/api/workspaces/{workspace_id}/clip", status_code=201)
async def ingest_browser_clip(workspace_id: str, payload: BrowserClipRequest) -> dict[str, Any]:
    """Human-in-the-loop Browser Companion Extension bridge (Chrome/Edge -> local Stalker++)."""
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    dossier_item = None
    if payload.pin_to_dossier:
        dossier_item = store.add_dossier_item(
            workspace_id=workspace_id,
            field_key=payload.field_key.strip() or "Browser Clip",
            field_value=f"{payload.title.strip()} — {payload.selected_text.strip()[:260]}",
            category="browser_clip",
            source_url=payload.url.strip(),
            note="Captured via Stalker++ Browser Companion",
        )
    doc = ingest_manual_snippet(
        text=f"{payload.title}\n{payload.selected_text}",
        source_url=payload.url.strip(),
        title=payload.title.strip(),
    )
    chat_res = None
    if payload.analyze_with_agent:
        chat_res = await handle_chat_turn(
            store=store,
            workspace_id=workspace_id,
            prompt=f"Phân tích dữ liệu từ trình duyệt ({payload.url}): {payload.selected_text[:600]}",
            live_search=False,
            deep_mode=False,
            playbook_registry=playbook_registry,
        )
    return {
        "clipped": True,
        "dossier_item": dossier_item,
        "extracted_claims": [c.model_dump(mode="json") for c in doc.claims],
        "agent_analysis": chat_res,
    }


@app.get("/api/workspaces/{workspace_id}/export/obsidian", response_class=PlainTextResponse)
async def export_workspace_obsidian(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(False, description="Export only user-verified dossier items and verified claims"),
    deep_read: bool = Query(False, description="Deep-read confirmed PDF/XLSX/Scribd/Studocu links in dossier"),
) -> Response:
    """Export verified dossier and 8D knowledge graph as an Obsidian Markdown note."""
    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    dossier = store.list_dossier_items(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path) if deep_read else []
    md_text = export_obsidian_markdown(
        snapshot,
        dossier,
        redact=redact,
        verified_only=verified_only,
        deep_docs=deep_docs,
    )
    fname = build_export_filename(snapshot.workspace.name, "md", prefix="Ho_So_Tong_Hop", redact=redact)
    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/stix")
def export_workspace_stix(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(False, description="Export only user-verified dossier items and verified claims"),
) -> JSONResponse:
    """Export workspace entities, relationships, and dossier as a STIX 2.1 JSON bundle."""
    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    dossier = store.list_dossier_items(workspace_id)
    fname = build_export_filename(snapshot.workspace.name, "stix.json", prefix="Ho_So_STIX", redact=redact)
    return JSONResponse(
        content=export_stix_bundle(snapshot, dossier, redact=redact, verified_only=verified_only),
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/docx")
async def export_workspace_docx(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(True, description="Export only user-verified dossier items and verified claims"),
    use_ai: bool = Query(False, description="Synthesize structured Chuyên án 0-9 report with Gemini AI"),
) -> Response:
    """Export a Chuyên án 0 → 9 Word (.docx) dossier report (local deterministic or AI-synthesized)."""
    from app.core.classified_pdf_exporter import (
        _build_fallback_brief,
        _build_source_registry,
        render_case_dossier_docx,
        synthesize_ai_intelligence_brief,
    )

    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    clean = redact_pii if redact else (lambda x: str(x or ""))
    dossier = store.list_dossier_items(workspace_id)
    chat_messages = store.list_chat_messages(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path)
    if use_ai:
        brief, registry, url_to_code = await synthesize_ai_intelligence_brief(
            snapshot, dossier, chat_messages, deep_docs, db_path=store.db_path, redact=redact
        )
    else:
        registry, url_to_code = _build_source_registry(
            snapshot, dossier, chat_messages, deep_docs, clean, verified_only=verified_only
        )
        brief = _build_fallback_brief(
            snapshot, dossier, chat_messages, registry, url_to_code, clean, verified_only=verified_only
        )
    docx_bytes = render_case_dossier_docx(snapshot, dossier, brief, registry, url_to_code, redact=redact)
    fname = build_export_filename(snapshot.workspace.name, "docx", prefix="Ho_So_Chuyen_An", redact=redact)
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/pdf")
async def export_workspace_pdf(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(True, description="Export only user-verified dossier items and verified claims"),
) -> Response:
    """Render a local deterministic Chuyên án 0 → 9 Case-File PDF (100% Vietnamese Unicode, zero Cloud AI calls)."""
    from app.core.classified_pdf_exporter import (
        _build_fallback_brief,
        _build_source_registry,
        render_classified_dossier_pdf,
    )

    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    clean = redact_pii if redact else (lambda x: str(x or ""))
    dossier = store.list_dossier_items(workspace_id)
    chat_messages = store.list_chat_messages(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path)
    registry, url_to_code = _build_source_registry(
        snapshot,
        dossier,
        chat_messages,
        deep_docs,
        clean,
        verified_only=verified_only,
    )
    brief = _build_fallback_brief(
        snapshot, dossier, chat_messages, registry, url_to_code, clean, verified_only=verified_only
    )
    pdf_bytes = render_classified_dossier_pdf(
        snapshot,
        dossier,
        brief,
        registry,
        url_to_code,
        redact=redact,
        verified_only=verified_only,
    )
    fname = build_export_filename(snapshot.workspace.name, "pdf", prefix="Ho_So_Chuyen_An_Cuc_Bo", redact=redact)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/ai-pdf")
async def export_workspace_classified_ai_pdf(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
) -> Response:
    """Synthesize an anti-hallucination Chuyên án 0 → 9 Case-File Brief (Gemini >= 3.1-flash-lite) and render A4 PDF."""
    from app.core.classified_pdf_exporter import (
        render_classified_dossier_pdf,
        synthesize_ai_intelligence_brief,
    )

    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    dossier = store.list_dossier_items(workspace_id)
    chat_messages = store.list_chat_messages(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path)
    brief, registry, url_to_code = await synthesize_ai_intelligence_brief(
        snapshot,
        dossier,
        chat_messages,
        deep_docs,
        db_path=store.db_path,
        redact=redact,
    )
    pdf_bytes = render_classified_dossier_pdf(
        snapshot,
        dossier,
        brief,
        registry,
        url_to_code,
        redact=redact,
    )
    fname = build_export_filename(snapshot.workspace.name, "pdf", prefix="Ho_So_Chuyen_An", redact=redact)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/xlsx")
async def export_workspace_xlsx(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(True, description="Export only user-verified dossier items and verified claims"),
) -> Response:
    """Deep-read confirmed PDF/XLSX/Scribd/Studocu documents and export a multi-sheet Excel (.xlsx) workbook."""
    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    dossier = store.list_dossier_items(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path)
    xlsx_bytes = export_verified_xlsx(
        snapshot,
        dossier,
        deep_docs,
        redact=redact,
        verified_only=verified_only,
    )
    fname = build_export_filename(snapshot.workspace.name, "xlsx", prefix="Ho_So_Chuyen_An", redact=redact)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/html", response_class=HTMLResponse)
async def export_workspace_html(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(True, description="Export only user-verified dossier items and verified claims"),
    use_ai: bool = Query(False, description="Synthesize structured Chuyên án 0-9 report with Gemini AI"),
) -> HTMLResponse:
    """Render a print-ready A4 Chuyên án 0 → 9 Editorial HTML report (local deterministic or AI-synthesized)."""
    from app.core.classified_pdf_exporter import (
        _build_fallback_brief,
        _build_source_registry,
        render_case_dossier_html,
        synthesize_ai_intelligence_brief,
    )

    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    clean = redact_pii if redact else (lambda x: str(x or ""))
    dossier = store.list_dossier_items(workspace_id)
    chat_messages = store.list_chat_messages(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path)
    if use_ai:
        brief, registry, url_to_code = await synthesize_ai_intelligence_brief(
            snapshot, dossier, chat_messages, deep_docs, db_path=store.db_path, redact=redact
        )
    else:
        registry, url_to_code = _build_source_registry(
            snapshot, dossier, chat_messages, deep_docs, clean, verified_only=verified_only
        )
        brief = _build_fallback_brief(
            snapshot, dossier, chat_messages, registry, url_to_code, clean, verified_only=verified_only
        )
    html_str = render_case_dossier_html(
        snapshot,
        dossier,
        brief,
        registry,
        url_to_code,
        redact=redact,
        verified_only=verified_only,
    )
    fname = build_export_filename(snapshot.workspace.name, "html", prefix="Ho_So_Chuyen_An", redact=redact)
    return HTMLResponse(
        content=html_str,
        headers={"Content-Disposition": f'inline; filename="{fname}"'},
    )


@app.get("/api/workspaces/{workspace_id}/export/json")
async def export_workspace_verified_json(
    workspace_id: str,
    redact: bool = Query(False, description="Mask emails, phone numbers, DOBs, and IDs"),
    verified_only: bool = Query(True, description="Export only user-verified dossier items and verified claims"),
) -> JSONResponse:
    """Export Unified Case Dossier JSON including full chat transcript, verified dossier, 8D graph, and deep-read excerpts."""
    from app.core.classified_pdf_exporter import compile_unified_case_bundle

    snapshot = store.get_graph(workspace_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Workspace not found")
    dossier = store.list_dossier_items(workspace_id)
    chat_messages = store.list_chat_messages(workspace_id)
    deep_docs = await collect_verified_dossier_deep_excerpts(snapshot, dossier, db_path=store.db_path)
    bundle = compile_unified_case_bundle(snapshot, dossier, chat_messages, deep_docs, redact=redact)
    bundle["verified_only"] = verified_only
    bundle["verified_dossier_items"] = bundle["dossier_items"]
    fname = build_export_filename(snapshot.workspace.name, "json", prefix="Ho_So_Tong_Hop", redact=redact)
    return JSONResponse(
        content=bundle,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/cache/document/stats")
def get_document_cache_stats() -> dict[str, Any]:
    """Return stats for the 2-table persistent document & OCR cache."""
    from app.core.document_cache import DocumentCache

    return DocumentCache(store.db_path).stats()


@app.delete("/api/cache/document")
def clear_document_cache(doc_type: Optional[str] = Query(None)) -> dict[str, int]:
    """Clear persistent document/OCR cache (optionally filtered by doc_type)."""
    from app.core.document_cache import DocumentCache

    return DocumentCache(store.db_path).clear(doc_type=doc_type)


@app.get("/api/cache/document/snapshot")
def get_document_evidence_snapshot(
    url: str = Query(..., description="Original source URL to look up in local persistent cache"),
    terms: str = Query("", description="Comma-separated target terms to center the ±window snapshot around"),
    window: int = Query(10, ge=1, le=40),
) -> dict[str, Any]:
    """Return a Local Evidence Snapshot (±window lines + pinned column_headers) even if origin returns 503/403."""
    from app.core.document_cache import DocumentCache, build_evidence_snapshot

    cache = DocumentCache(store.db_path)
    query_terms = [t.strip() for t in terms.split(",") if t.strip()]
    entry = cache.get_best_snapshot_entry(url, query_terms)
    wayback_url = f"https://web.archive.org/web/*/{url.strip()}" if url.strip().startswith(("http://", "https://")) else ""
    if entry is None:
        return {"found": False, "url": url, "wayback_url": wayback_url}

    meta = entry.get("metadata") or {}
    snap = build_evidence_snapshot(
        entry["extracted_text"],
        query_terms,
        column_headers=meta.get("column_headers") or [],
        window=window,
    )
    return {
        "found": True,
        "url": entry["url"],
        "doc_type": entry["doc_type"],
        "is_stale": bool(entry.get("is_stale")),
        "wayback_url": wayback_url,
        **snap,
    }


@app.get("/llms.txt", response_class=PlainTextResponse)
def serve_llms_txt() -> str:
    path = REPO_ROOT / "llms.txt"
    return path.read_text(encoding="utf-8") if path.exists() else "# Stalker++\n"


@app.get("/llms-full.txt", response_class=PlainTextResponse)
def serve_llms_full_txt() -> str:
    path = REPO_ROOT / "llms-full.txt"
    return path.read_text(encoding="utf-8") if path.exists() else "# Stalker++\n"


@app.get("/api/catalog.json")
def serve_catalog_json() -> JSONResponse:
    path = REPO_ROOT / "catalog.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="catalog.json not found")
    return JSONResponse(content=json.loads(path.read_text(encoding="utf-8")))


@app.get("/assets/{asset_path:path}")
def serve_frontend_asset(asset_path: str) -> FileResponse:
    target = (FRONTEND_DIST_DIR / "assets" / asset_path).resolve()
    assets_root = (FRONTEND_DIST_DIR / "assets").resolve()
    if not str(target).startswith(str(assets_root)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(target)


_FAVICON_MIME = {
    "favicon.svg": "image/svg+xml",
    "dupin-logo.svg": "image/svg+xml",
    "favicon.ico": "image/x-icon",
    "favicon-32x32.png": "image/png",
    "apple-touch-icon.png": "image/png",
}


@app.get("/favicon.svg")
@app.get("/favicon.ico")
@app.get("/favicon-32x32.png")
@app.get("/apple-touch-icon.png")
@app.get("/dupin-logo.svg")
def serve_public_icon(request: Request) -> FileResponse:
    name = request.url.path.lstrip("/")
    media = _FAVICON_MIME.get(name)
    if not media:
        raise HTTPException(status_code=404, detail="Icon not found")
    for base in (FRONTEND_DIST_DIR, REPO_ROOT / "frontend" / "public"):
        cand = (base / name).resolve()
        if cand.is_file():
            return FileResponse(
                cand,
                media_type=media,
                headers={"Cache-Control": "public, max-age=86400"},
            )
    raise HTTPException(status_code=404, detail="Icon not found")


@app.get("/", response_class=HTMLResponse)
def serve_workbench_ui() -> str:
    built_index = FRONTEND_DIST_DIR / "index.html"
    if built_index.is_file():
        return built_index.read_text(encoding="utf-8")
    return WORKBENCH_HTML


@app.get("/legacy", response_class=HTMLResponse)
def serve_legacy_workbench_ui() -> str:
    return WORKBENCH_HTML


@app.get("/api/evaluation/benchmark")
async def evaluation_benchmark_endpoint() -> dict[str, Any]:
    return await run_thesis_benchmark()


@app.post("/api/mcp")
async def mcp_http_endpoint(request: dict[str, Any]) -> dict[str, Any]:
    return await handle_mcp_request(request, store)


@app.get("/api/mcp/activity")
def mcp_activity_endpoint(workspace_id: Optional[str] = None, limit: int = 30) -> dict[str, Any]:
    clamped = max(1, min(int(limit), 60))
    return {
        "events": get_recent_mcp_activity(workspace_id=workspace_id, limit=clamped),
        "mcp_http_url": "http://127.0.0.1:8000/api/mcp",
        "server_time": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/workspaces/{workspace_id}/exports")
def list_workspace_exports_endpoint(workspace_id: str, matched_only: bool = False) -> dict[str, Any]:
    snap = store.get_graph(workspace_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Workspace not found")
    export_dir = (store.db_path.parent / "exports").resolve()
    if not export_dir.is_dir():
        return {"exports": []}

    import re as _re
    from urllib.parse import quote as _url_quote

    ws_ascii = strip_vietnamese_accents(snap.workspace.name or "").lower()
    raw_tokens = [t for t in _re.split(r"[^a-z0-9]+", ws_ascii) if len(t) >= 3]
    stop_tokens = {"chuyen", "ho", "so", "he", "thong", "tong", "hop", "dieu", "tra", "dupin", "case", "audit"}
    sig_tokens = [t for t in raw_tokens if t not in stop_tokens][:6]

    items: list[dict[str, Any]] = []
    for p in export_dir.iterdir():
        if not p.is_file() or p.suffix.lower() != ".pdf":
            continue
        st = p.stat()
        fname_l = p.name.lower()
        hits = sum(1 for tok in sig_tokens if tok in fname_l)
        matched = hits >= min(2, len(sig_tokens)) if sig_tokens else False
        if matched_only and not matched:
            continue
        enc_name = _url_quote(p.name, safe="")
        items.append(
            {
                "filename": p.name,
                "size_bytes": st.st_size,
                "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                "matched": matched,
                "view_url": f"/api/exports/file/{enc_name}",
                "download_url": f"/api/exports/file/{enc_name}?download=true",
            }
        )

    items.sort(key=lambda x: (bool(x["matched"]), x["modified_at"]), reverse=True)
    return {"exports": items[:30]}


@app.get("/api/workspaces/{workspace_id}/cross-links")
def list_workspace_cross_links_endpoint(workspace_id: str, limit: int = 25) -> dict[str, Any]:
    snap = store.get_graph(workspace_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Workspace not found")
    links = store.find_cross_workspace_links(workspace_id, limit=limit)
    return {"workspace_id": workspace_id, "count": len(links), "links": links}


@app.get("/api/workspaces/{workspace_id}/evidence")
def list_workspace_evidence_endpoint(workspace_id: str, limit: int = 100) -> dict[str, Any]:
    from app.core.evidence_vault import EvidenceVault

    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    snaps = EvidenceVault(store.db_path).list_snapshots(workspace_id, limit=limit)
    return {"workspace_id": workspace_id, "count": len(snaps), "snapshots": snaps}


@app.post("/api/workspaces/{workspace_id}/evidence/archive")
async def archive_workspace_evidence_endpoint(workspace_id: str, payload: EvidenceArchiveRequest) -> dict[str, Any]:
    from app.core.evidence_vault import EvidenceVault

    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    vault = EvidenceVault(store.db_path)
    if payload.content is not None and payload.content.strip():
        snap = vault.archive_bytes(
            workspace_id,
            payload.url.strip(),
            payload.content.encode("utf-8"),
            mime_type="text/plain; charset=utf-8",
            title=payload.title.strip() or payload.url.strip(),
        )
        return {"ok": True, "source": "inline_content", "snapshot": snap}
    res = await vault.archive_url(workspace_id, payload.url.strip(), title=payload.title.strip())
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=str(res.get("error") or "Failed to archive public URL"))
    return res


@app.get("/api/evidence/file/{snapshot_id}")
def serve_evidence_snapshot(snapshot_id: str, download: bool = False) -> FileResponse:
    from app.core.evidence_vault import EvidenceVault

    if not snapshot_id or "/" in snapshot_id or "\\" in snapshot_id or ".." in snapshot_id:
        raise HTTPException(status_code=400, detail="Invalid snapshot ID")
    resolved = EvidenceVault(store.db_path).resolve_snapshot_file(snapshot_id)
    if not resolved:
        raise HTTPException(status_code=404, detail="Evidence snapshot not found")
    target, mime, fname = resolved
    disp = "attachment" if download else "inline"
    return FileResponse(
        target,
        media_type=mime,
        headers={"Content-Disposition": f'{disp}; filename="{fname}"'},
    )


class NodeMergeRequest(BaseModel):
    primary_node_id: str = Field(..., min_length=1)
    merge_node_ids: list[str] = Field(..., min_length=1)


class HypothesisUpsertRequest(BaseModel):
    hypothesis_id: Optional[str] = None
    statement: str = Field(..., min_length=3)
    status: str = "OPEN"
    supporting: list[str] = Field(default_factory=list)
    contradicting: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    confidence: float = 0.5


@app.get("/api/graph/global")
def get_global_master_graph(limit_nodes: int = 240) -> dict[str, Any]:
    """Unified Knowledge Graph across ALL investigation workspaces, bridging shared entities/MSTs/ORCIDs."""
    return store.build_global_master_graph(limit_nodes=limit_nodes)


@app.get("/api/graph/shortest-path")
def find_global_shortest_path(
    source: str = Query(..., min_length=1),
    target: str = Query(..., min_length=1),
    max_hops: int = 5,
    max_paths: int = 5,
) -> dict[str, Any]:
    """Find weighted shortest connection chains across single or multiple workspaces."""
    from app.core.graph_analytics import find_shortest_paths_between_entities

    global_g = store.build_global_master_graph(limit_nodes=400)
    return find_shortest_paths_between_entities(
        global_g,
        source,
        target,
        max_hops=max_hops,
        max_paths=max_paths,
    )


@app.post("/api/workspaces/{workspace_id}/nodes/merge")
def merge_workspace_nodes(workspace_id: str, payload: NodeMergeRequest) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    res = store.merge_nodes(workspace_id, payload.primary_node_id, payload.merge_node_ids)
    if not res:
        raise HTTPException(status_code=400, detail="Invalid node IDs or nothing to merge")
    return res


@app.get("/api/evidence/search")
def search_local_evidence_vault(
    q: str = Query(..., min_length=2),
    limit: int = 12,
    exact_word: bool = False,
) -> dict[str, Any]:
    """Hybrid FTS5 + accent-normalized RAG search across all locally cached PDF/XLSX/OCR documents."""
    from app.core.document_cache import DocumentCache

    hits = DocumentCache(store.db_path).search_hybrid(q, limit=limit, exact_word=exact_word)
    return {"query": q, "count": len(hits), "hits": hits}


class PruneSourcesRequest(BaseModel):
    urls: list[str] = Field(default_factory=list)


@app.get("/api/workspaces/{workspace_id}/sources")
async def audit_workspace_sources_endpoint(workspace_id: str, check_live: bool = False) -> dict[str, Any]:
    from app.core.source_hygiene import audit_workspace_sources

    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return await audit_workspace_sources(store, workspace_id, check_live=check_live)


@app.post("/api/workspaces/{workspace_id}/sources/prune")
def prune_workspace_sources_endpoint(workspace_id: str, payload: PruneSourcesRequest) -> dict[str, Any]:
    from app.core.source_hygiene import prune_workspace_source_urls

    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return prune_workspace_source_urls(store, workspace_id, payload.urls)


@app.get("/api/workspaces/{workspace_id}/hypotheses")
def list_workspace_hypotheses(workspace_id: str) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    items = store.list_hypotheses(workspace_id)
    return {"workspace_id": workspace_id, "count": len(items), "hypotheses": items}


@app.post("/api/workspaces/{workspace_id}/hypotheses")
def upsert_workspace_hypothesis(workspace_id: str, payload: HypothesisUpsertRequest) -> dict[str, Any]:
    if not store.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    item = store.upsert_hypothesis(
        workspace_id,
        payload.statement,
        status=payload.status,
        supporting=payload.supporting,
        contradicting=payload.contradicting,
        gaps=payload.gaps,
        confidence=payload.confidence,
        hypothesis_id=payload.hypothesis_id,
    )
    return {"ok": True, "hypothesis": item}


@app.delete("/api/hypotheses/{hypothesis_id}")
def delete_workspace_hypothesis(hypothesis_id: str) -> dict[str, Any]:
    deleted = store.delete_hypothesis(hypothesis_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Hypothesis not found")
    return {"deleted": True, "id": hypothesis_id}


@app.get("/api/exports/file/{filename}")
def serve_saved_export_pdf(filename: str, download: bool = False) -> FileResponse:
    if not filename or "/" in filename or "\\" in filename or ".." in filename or not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Invalid export filename")
    export_dir = (store.db_path.parent / "exports").resolve()
    target = (export_dir / filename).resolve()
    if target.parent != export_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="Export PDF not found")
    disp = "attachment" if download else "inline"
    return FileResponse(
        target,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disp}; filename="{target.name}"'},
    )
