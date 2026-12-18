"""Model Context Protocol (MCP) JSON-RPC 2.0 Server for external AI Agents (Antigravity, Claude Code, Codex)."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import sys
from typing import Any, Optional
from urllib.parse import urldefrag
import uuid

from app.agents.critic import CriticVerifierAgent
from app.agents.reader import ReaderAgent
from app.agents.resolver import EntityResolutionAgent
from app.connectors.web_fetcher import ingest_manual_snippet
from app.connectors.web_search import DorkRequest, generate_smart_dorks
from app.core.graph_store import GraphStore
from app.core import live_events as _live_events
from app.core.schemas import EdgeCreate, NodeCreate, WorkspaceCreate

_MCP_ACTIVITY_LOG: deque[dict[str, Any]] = deque(maxlen=60)


def get_recent_mcp_activity(workspace_id: Optional[str] = None, limit: int = 30) -> list[dict[str, Any]]:
    """Return newest-first live MCP tool telemetry entries for Dashboard activity monitor."""
    events = list(reversed(_MCP_ACTIVITY_LOG))
    if workspace_id:
        events = [ev for ev in events if ev.get("workspace_id") in ("", workspace_id)]
    return events[: max(1, min(limit, 60))]

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "stalker_generate_dorks",
        "description": "Generate targeted Boolean OSINT search dorks with Vietnamese variants and negative filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "full_name": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "organizations": {"type": "array", "items": {"type": "string"}},
                "locations": {"type": "array", "items": {"type": "string"}},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "negative_keywords": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["full_name"],
        },
    },
    {
        "name": "stalker_ingest_snippet",
        "description": "Ingest a public text snippet into a workspace, auto-extracting claims onto a target node.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "target_label": {"type": "string"},
                "text": {"type": "string"},
                "source_url": {"type": "string"},
            },
            "required": ["workspace_id", "target_label", "text"],
        },
    },
    {
        "name": "stalker_analyze_and_verify",
        "description": "Run ReaderAgent + CriticVerifierAgent on unstructured text to extract and commit verified nodes & edges.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "subject_label": {"type": "string"},
                "text": {"type": "string"},
                "source_url": {"type": "string"},
            },
            "required": ["workspace_id", "subject_label", "text"],
        },
    },
    {
        "name": "stalker_resolve_entities",
        "description": "Compare two nodes in the Knowledge Graph across all 8 dimensions using EntityResolutionAgent.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_a_id": {"type": "string"},
                "node_b_id": {"type": "string"},
            },
            "required": ["node_a_id", "node_b_id"],
        },
    },
    {
        "name": "stalker_search_graph",
        "description": "Search workspace nodes across 8D claims using hybrid SQLite FTS5 BM25 + Jaro-Winkler.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["workspace_id", "query"],
        },
    },
    {
        "name": "stalker_suggest_pivots",
        "description": "Rank nodes in a workspace by Information Gain potential to decide the next OSINT pivot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "top_k": {"type": "integer", "default": 5},
            },
            "required": ["workspace_id"],
        },
    },
    {
        "name": "stalker_deep_investigate",
        "description": "Run the full Deep ReAct OSINT pipeline (Anchor Decoding + Intersection Search + Studocu/Scribd Mirror Pivoting + 8D Graph).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "prompt": {"type": "string"},
                "live_search": {"type": "boolean", "default": True},
                "deep_mode": {"type": "boolean", "default": True},
            },
            "required": ["workspace_id", "prompt"],
        },
    },
    {
        "name": "stalker_decode_anchors",
        "description": "Decode high-entropy OSINT anchors (Vietnamese student IDs, academic emails, document numbers, class/LHP codes).",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "stalker_scan_username",
        "description": "Sherlock/Maigret/Social-Analyzer-inspired public username sweep across 14 developer & social platforms with 0-100 confidence scores and recursive bio pivot extraction.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string"},
                "target_hints": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["username"],
        },
    },
    {
        "name": "stalker_analyze_phone",
        "description": "PhoneInfoga-inspired E.164 & Vietnamese carrier analyzer generating normalized multi-format public search dorks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "phone": {"type": "string"},
                "name_hint": {"type": "string"},
            },
            "required": ["phone"],
        },
    },
    {
        "name": "stalker_recon_domain_email",
        "description": "theHarvester/Amass-inspired passive DNS (Cloudflare DoH MX/TXT), RDAP/crt.sh subdomains, plus public Gravatar & OpenPGP email identity lookup.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {"type": "string"},
                "email": {"type": "string"},
                "full_name": {"type": "string"},
            },
        },
    },
    {
        "name": "dupin_plan_selectivity_queries",
        "description": "Dupin v3 Dynamic Selectivity-First & Disjoint-Context query planner (Tier 0/1/2 + List-emitting vs Profile-emitting + Partial-Name classification).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "dupin_read_doc_cached",
        "description": "Dupin v3 2-table cached deep document reader (PDF/XLSX/HTML/OCR) with 503/403 stale fallback, exact_word boundary matching, Excel column_filter, and OCR page range slicing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "target_terms": {"type": "array", "items": {"type": "string"}},
                "exact_word": {"type": "boolean", "default": False},
                "column_filter": {"type": "object", "additionalProperties": {"type": "string"}},
                "max_excerpts": {"type": "integer", "default": 12},
                "start_page": {"type": "integer"},
                "end_page": {"type": "integer"},
                "max_ocr_pages": {"type": "integer", "default": 15},
            },
            "required": ["url"],
        },
    },
    {
        "name": "dupin_search_wayback_cdx",
        "description": "Dupin v3 general-purpose Wayback Machine CDX archival prefix search for recovering historical/deleted public URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url_or_domain": {"type": "string"},
                "from_year": {"type": "integer"},
                "to_year": {"type": "integer"},
            },
            "required": ["url_or_domain"],
        },
    },
    {
        "name": "dupin_search_web",
        "description": "Execute a single atomic public web search (Serper/SearXNG/ddgs) with optional Layer 2 Gatekeeper filtering and rejection telemetry. Avoid chaining OR operators; issue separate focused queries for highest precision.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "target_prompt": {"type": "string", "description": "Optional target clues for L2 Gatekeeper scoring/filtering."},
                "max_results": {"type": "integer", "default": 12},
                "region": {"type": "string", "default": "auto"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "dupin_scan_portal_3format",
        "description": "Scan a public school/org portal page across all 3 formats (HTML tables, embedded PDF/XLSX links, and raster table images via OCR), backed by Phase 1 DocumentCache.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "target_terms": {"type": "array", "items": {"type": "string"}},
                "birth_year": {"type": "integer"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "dupin_sync_chat_turn",
        "description": "Sync the user's original question and/or the AI agent's full investigation report (with clickable source cards) directly into the Dupin Workbench chat UI so MCP clients and http://localhost:8000 stay 100% in sync.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "user_prompt": {"type": "string", "description": "Original user question to display in Dupin chat UI."},
                "assistant_report": {"type": "string", "description": "Full verbatim investigation report to display in Dupin chat UI."},
                "sources": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Optional list of source cards ({title, url, snippet, match_score, matched_clues}).",
                },
            },
            "required": ["workspace_id"],
        },
    },
    {
        "name": "dupin_save_dossier",
        "description": "Save verified facts into the Dupin Workbench Right-Panel Dossier (supports both Primary Target and entity-scoped Related Persons via subject_name & subject_relation).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field_key": {"type": "string"},
                            "field_value": {"type": "string"},
                            "category": {"type": "string"},
                            "source_url": {"type": "string"},
                            "note": {"type": "string"},
                            "subject_name": {"type": "string"},
                            "subject_relation": {"type": "string"},
                        },
                        "required": ["field_key", "field_value"],
                    },
                },
            },
            "required": ["workspace_id", "items"],
        },
    },
    {
        "name": "dupin_compile_case_dossier",
        "description": "Compile ALL investigation data of a workspace into a Unified Case Bundle and automatically save the rendered A4 Classified PDF into backend/data/exports/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "run_ai_summary": {"type": "boolean", "default": True},
                "save_pdf": {"type": "boolean", "default": True},
                "redact": {"type": "boolean", "default": False},
            },
            "required": ["workspace_id"],
        },
    },
    {
        "name": "dupin_manage_workspace",
        "description": "List, inspect, or create Dupin investigation workspaces directly via MCP.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "create", "get"]},
                "workspace_id": {"type": "string"},
                "name": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "dupin_upsert_graph_batch",
        "description": "Idempotently upsert Knowledge Graph nodes and edges by label in a single batch MCP call.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "nodes": {"type": "array", "items": {"type": "object"}},
                "edges": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["workspace_id"],
        },
    },
    {
        "name": "dupin_fetch_page_structured",
        "description": "Fetch a public webpage with legacy SSL fallback and extract clean excerpts, HTML tables, document links, and embedded script JSON blobs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "target_terms": {"type": "array", "items": {"type": "string"}},
                "exact_word": {"type": "boolean", "default": False},
                "max_excerpts": {"type": "integer", "default": 12},
            },
            "required": ["url"],
        },
    },
    {
        "name": "dupin_batch_pipeline",
        "description": "Code Mode Batching: execute up to 6 searches, 6 documents (with OCR page slicing), and 6 structured pages in parallel in 1 MCP roundtrip with URL deduplication and optional gatekeeper filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "searches": {"type": "array", "items": {"type": "string"}},
                "documents": {"type": "array", "items": {"type": "object"}},
                "pages": {"type": "array", "items": {"type": "object"}},
                "dedupe_urls": {"type": "boolean", "default": True},
                "gatekeeper_profile": {"type": "string"},
                "exclude_hints": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "dupin_gatekeeper_score",
        "description": "Score up to 40 search candidates using Google Decisions API (gemini-decision-1) with automatic fallback to local Layer 2 Gatekeeper.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_profile": {"type": "string"},
                "candidates": {"type": "array", "items": {"type": "object"}},
                "exclude_hints": {"type": "array", "items": {"type": "string"}},
                "threshold_accept": {"type": "number", "default": 0.65},
                "threshold_review": {"type": "number", "default": 0.35},
            },
            "required": ["target_profile", "candidates"],
        },
    },
    {
        "name": "dupin_find_cross_case_links",
        "description": "Discover shared entities, Vietnamese Tax IDs (MST), ORCIDs, emails, and sources linking the active workspace to all other workspaces.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "limit": {"type": "integer", "default": 25},
            },
            "required": ["workspace_id"],
        },
    },
    {
        "name": "dupin_list_plugins",
        "description": "List all registered OSINT connector plugins with live enable/disable status and API-key health.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "dupin_run_plugin",
        "description": "Execute a single enabled OSINT plugin directly on a query.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plugin_id": {"type": "string"},
                "query": {"type": "string"},
                "workspace_id": {"type": "string"},
                "event_type": {"type": "string"},
            },
            "required": ["plugin_id", "query"],
        },
    },
    {
        "name": "dupin_run_event_cascade",
        "description": "Trigger EventDrivenPluginBus multi-hop OSINT cascade from seed events (HANDLE_FOUND, EMAIL_FOUND, DOMAIN_FOUND, PHONE_FOUND).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "seed_events": {"type": "array", "items": {"type": "object"}},
                "workspace_id": {"type": "string"},
                "max_hops": {"type": "integer", "default": 2},
                "max_events_per_hop": {"type": "integer", "default": 6},
            },
            "required": ["seed_events"],
        },
    },
    {
        "name": "dupin_archive_evidence",
        "description": "Freeze a public URL (with NCBI E-utilities official fallback for PubMed) or inline text into the SHA-256 immutable Evidence Vault.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "url": {"type": "string"},
                "title": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["workspace_id", "url"],
        },
    },
    {
        "name": "dupin_find_hidden_paths",
        "description": "Find weighted shortest connection chains (K-shortest paths) between any two entities across a single or global cross-workspace Knowledge Graph.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "target": {"type": "string"},
                "max_hops": {"type": "integer", "default": 5},
                "max_paths": {"type": "integer", "default": 5},
            },
            "required": ["source", "target"],
        },
    },
    {
        "name": "dupin_merge_entities",
        "description": "Deduplicate and merge duplicate entity nodes inside a workspace Knowledge Graph, preserving claims, aliases, and edges.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "primary_node_id": {"type": "string"},
                "merge_node_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["workspace_id", "primary_node_id", "merge_node_ids"],
        },
    },
    {
        "name": "dupin_search_evidence_vault",
        "description": "Offline Hybrid FTS5 + Vietnamese accent-normalized RAG search across all locally cached PDF/XLSX/OCR documents in DocumentCache.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 12},
                "exact_word": {"type": "boolean", "default": False},
            },
            "required": ["query"],
        },
    },
    {
        "name": "dupin_manage_hypotheses",
        "description": "Manage competing ACH (Analysis of Competing Hypotheses) hypotheses for an investigation workspace (list, upsert, delete).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "upsert", "delete"]},
                "workspace_id": {"type": "string"},
                "hypothesis_id": {"type": "string"},
                "statement": {"type": "string"},
                "status": {"type": "string", "enum": ["OPEN", "SUPPORTED", "REFUTED", "INCONCLUSIVE"]},
                "supporting": {"type": "array", "items": {"type": "string"}},
                "contradicting": {"type": "array", "items": {"type": "string"}},
                "gaps": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "dupin_graph_intelligence",
        "description": "Compute Adamic-Adar hidden-link predictions, community clusters, bridge nodes, unverified edges, and ready-to-run search queries to guide MCP Agent investigation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "scope": {"type": "string", "enum": ["workspace", "global"], "default": "workspace"},
                "top_k_links": {"type": "integer", "default": 12},
            },
            "required": ["workspace_id"],
        },
    },
    {
        "name": "dupin_verify_graph_edge",
        "description": "Verify, weaken, or reject an existing Knowledge Graph edge after checking evidence and attach an evidence quote + verified source URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "edge_id": {"type": "string"},
                "status": {"type": "string", "enum": ["VERIFIED", "HYPOTHESIS", "REJECTED"]},
                "confidence": {"type": "number"},
                "evidence_quote": {"type": "string"},
                "source_url": {"type": "string"},
            },
            "required": ["edge_id", "status"],
        },
    },
]


async def run_reader_and_critic_pipeline(
    store: GraphStore,
    workspace_id: str,
    subject_label: str,
    text: str,
    source_url: str,
) -> dict[str, Any]:
    """Execute ReaderAgent -> CriticVerifierAgent and commit verified nodes/edges to GraphStore."""
    reader = ReaderAgent()
    critic = CriticVerifierAgent()

    extraction = await reader.extract(text=text, subject_label=subject_label, source_url=source_url)
    verified_claims, audited_triples = critic.audit_extraction(extraction, text)

    subject_node = store.upsert_node(
        workspace_id,
        NodeCreate(type="Person", label=subject_label, claims=verified_claims, confidence=0.65),
    )

    committed_edges = []
    for triple, status in audited_triples:
        obj_node = store.upsert_node(
            workspace_id,
            NodeCreate(type=triple.object_type, label=triple.object_label, confidence=triple.confidence),
        )
        edge = store.add_edge(
            workspace_id,
            EdgeCreate(
                source_id=subject_node.id,
                target_id=obj_node.id,
                relation=triple.relation,
                confidence=triple.confidence,
                status=status,  # type: ignore[arg-type]
                evidence_quote=triple.evidence_quote,
                source_url=triple.source_url,
                time_range=triple.time_range,
            ),
        )
        committed_edges.append(edge.model_dump(mode="json"))

    timeline = critic.reconstruct_and_audit_timeline(subject_node)
    return {
        "subject_node": subject_node.model_dump(mode="json"),
        "committed_edges": committed_edges,
        "timeline_audit": timeline.model_dump(mode="json"),
    }


async def handle_mcp_request(request: dict[str, Any], store: GraphStore) -> dict[str, Any]:
    """Process a JSON-RPC 2.0 MCP request (`initialize`, `tools/list`, `tools/call`) with live stderr audit logging."""
    import time as _time

    method = request.get("method", "")
    params = request.get("params") or {}
    is_tool_call = method == "tools/call"
    tool_name = str(params.get("name") or "") if is_tool_call else ""
    call_args = params.get("arguments") or {}
    ev_ws = str(call_args.get("workspace_id") or "").strip() if isinstance(call_args, dict) else ""
    t0 = _time.perf_counter()
    if is_tool_call:
        raw_args = json.dumps(call_args, ensure_ascii=False)
        print(f"[MCP LIVE ▶] {tool_name} | args={raw_args[:240]}", file=sys.stderr, flush=True)

    resp = await _dispatch_mcp_request(request, store)

    if is_tool_call:
        elapsed_ms = int((_time.perf_counter() - t0) * 1000)
        summary = "error" if "error" in resp else "ok"
        is_ok = "error" not in resp
        try:
            txt = resp.get("result", {}).get("content", [{}])[0].get("text", "")
            parsed_out = json.loads(txt) if txt else {}
            if isinstance(parsed_out, dict):
                if parsed_out.get("ok") is False:
                    is_ok = False
                if "admitted_count" in parsed_out:
                    summary = (
                        f"engines={parsed_out.get('engines_used')} admitted={parsed_out.get('admitted_count')}/"
                        f"{parsed_out.get('raw_count')} rejected={parsed_out.get('rejected_by_reason')}"
                    )
                elif "excerpts" in parsed_out:
                    summary = (
                        f"ok={parsed_out.get('ok')} doc={parsed_out.get('doc_type')} "
                        f"ocr={parsed_out.get('ocr_used', False)} cache={parsed_out.get('cache_hit', False)} "
                        f"excerpts={len(parsed_out.get('excerpts') or [])}"
                    )
                elif "snapshots" in parsed_out:
                    summary = f"ok={parsed_out.get('ok')} snapshots={len(parsed_out.get('snapshots') or [])}"
                elif "recommended_playbook" in parsed_out:
                    summary = (
                        f"playbook={parsed_out.get('recommended_playbook')} "
                        f"queries={len(parsed_out.get('ordered_queries') or [])}"
                    )
                elif "profiles" in parsed_out or "found_profiles" in parsed_out:
                    profs = parsed_out.get("profiles") or parsed_out.get("found_profiles") or []
                    summary = f"profiles={len(profs)}"
                elif "counts" in parsed_out:
                    summary = f"counts={parsed_out.get('counts')}"
                elif "saved_count" in parsed_out:
                    summary = f"saved_dossier={parsed_out.get('saved_count')}"
                elif "nodes_upserted" in parsed_out:
                    summary = f"nodes={parsed_out.get('nodes_upserted')} edges={parsed_out.get('edges_added')}"
                elif "path_count" in parsed_out:
                    summary = f"paths={parsed_out.get('path_count')}"
        except Exception:
            pass
        act_ev = {
            "id": str(uuid.uuid4())[:12],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool_name,
            "workspace_id": ev_ws,
            "elapsed_ms": elapsed_ms,
            "ok": is_ok,
            "summary": summary[:240],
        }
        _MCP_ACTIVITY_LOG.append(act_ev)
        _live_events.live_event_hub.publish("mcp_tool_called", act_ev, workspace_id=ev_ws)
        print(f"[MCP LIVE ✔] {tool_name} | {elapsed_ms}ms | {summary}", file=sys.stderr, flush=True)
    return resp


async def _dispatch_mcp_request(request: dict[str, Any], store: GraphStore) -> dict[str, Any]:
    """Internal JSON-RPC 2.0 MCP dispatcher."""
    req_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "stalker-pp-mcp", "version": "0.3.0"},
                "capabilities": {"tools": {}},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name")
        args = params.get("arguments") or {}

        if tool_name == "stalker_generate_dorks":
            dorks = generate_smart_dorks(DorkRequest(**args))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(dorks, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_ingest_snippet":
            doc = ingest_manual_snippet(
                text=args["text"],
                source_url=args.get("source_url", "manual://mcp-agent"),
            )
            node = store.upsert_node(
                args["workspace_id"],
                NodeCreate(type="Person", label=args["target_label"], claims=doc.claims, confidence=0.6),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(node.model_dump(mode="json"), ensure_ascii=False),
                        }
                    ]
                },
            }

        if tool_name == "stalker_analyze_and_verify":
            res = await run_reader_and_critic_pipeline(
                store=store,
                workspace_id=args["workspace_id"],
                subject_label=args["subject_label"],
                text=args["text"],
                source_url=args.get("source_url", "manual://mcp-agent"),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_resolve_entities":
            na = store.get_node(args["node_a_id"])
            nb = store.get_node(args["node_b_id"])
            if not na or not nb:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "One or both nodes not found"},
                }
            report = EntityResolutionAgent().compare_nodes(na, nb)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(report.model_dump(mode="json"), ensure_ascii=False),
                        }
                    ]
                },
            }

        if tool_name == "stalker_search_graph":
            hits = store.search_candidates(
                args["workspace_id"], args["query"], limit=int(args.get("limit", 10))
            )
            serializable = [
                {"node": h["node"].model_dump(mode="json"), "match_score": h["match_score"]}
                for h in hits
            ]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(serializable, ensure_ascii=False)}]
                },
            }

        if tool_name == "stalker_suggest_pivots":
            pivots = store.suggest_pivots(args["workspace_id"], top_k=int(args.get("top_k", 5)))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(pivots, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_deep_investigate":
            from app.agents.chat_orchestrator import handle_chat_turn

            res = await handle_chat_turn(
                store=store,
                workspace_id=args["workspace_id"],
                prompt=args["prompt"],
                live_search=bool(args.get("live_search", True)),
                deep_mode=bool(args.get("deep_mode", True)),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_decode_anchors":
            from app.core.anchor_decoder import decode_high_entropy_anchors

            decoded = decode_high_entropy_anchors(args["text"])
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(decoded, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_scan_username":
            from app.connectors.username_recon import scan_username_profiles

            res = await scan_username_profiles(
                args["username"], target_hints=args.get("target_hints") or []
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_analyze_phone":
            from app.connectors.phone_recon import analyze_phone_number

            res = analyze_phone_number(args["phone"], name_hint=args.get("name_hint", ""))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "stalker_recon_domain_email":
            from app.connectors.domain_email_recon import (
                infer_corporate_email_patterns,
                inspect_public_email_crypto_identity,
                run_full_passive_domain_recon,
            )

            out: dict[str, Any] = {}
            dom = str(args.get("domain") or "").strip()
            em = str(args.get("email") or "").strip()
            fname = str(args.get("full_name") or "").strip()
            if em:
                out["email_identity"] = await inspect_public_email_crypto_identity(em)
                if not dom and "@" in em:
                    dom = em.split("@")[-1]
            if dom:
                out["domain_recon"] = await run_full_passive_domain_recon(dom)
                if fname:
                    out["inferred_email_patterns"] = infer_corporate_email_patterns(fname, dom)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_plan_selectivity_queries":
            from dataclasses import asdict
            from app.core.anchor_decoder import decode_high_entropy_anchors
            from app.pipeline.layer1_intake import parse_user_prompt
            from app.pipeline.query_planner import build_selectivity_query_plan

            parsed = parse_user_prompt(args["prompt"])
            anchors = decode_high_entropy_anchors(args["prompt"])
            plan = build_selectivity_query_plan(parsed, anchors)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(asdict(plan), ensure_ascii=False)}]},
            }

        if tool_name == "dupin_read_doc_cached":
            from app.connectors.document_reader import fetch_and_inspect_document

            res = await fetch_and_inspect_document(
                args["url"],
                target_terms=args.get("target_terms") or [],
                db_path=store.db_path,
                exact_word=bool(args.get("exact_word", False)),
                column_filter=args.get("column_filter") if isinstance(args.get("column_filter"), dict) else None,
                max_excerpts=max(1, min(int(args.get("max_excerpts") or 12), 40)),
                start_page=int(args["start_page"]) if args.get("start_page") is not None else None,
                end_page=int(args["end_page"]) if args.get("end_page") is not None else None,
                max_ocr_pages=max(1, min(int(args.get("max_ocr_pages") or 15), 40)),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_search_wayback_cdx":
            from app.pipeline.agentic_harness import search_wayback_cdx_prefix

            res = await search_wayback_cdx_prefix(
                args["url_or_domain"],
                from_year=args.get("from_year"),
                to_year=args.get("to_year"),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_search_web":
            from app.connectors.web_search import WebSearchConnector
            from app.pipeline.layer1_intake import parse_user_prompt
            from app.pipeline.layer2_gatekeeper import _evaluate_relevance_detailed

            query = str(args.get("query") or "").strip()
            max_res = max(1, min(int(args.get("max_results") or 12), 20))
            region = str(args.get("region") or "auto")
            target_prompt = str(args.get("target_prompt") or "").strip()
            ws_doc = await WebSearchConnector(store.db_path).collect(query, max_results=max_res, region=region)
            raw_results = ws_doc.metadata.get("results", [])
            parsed_gate = parse_user_prompt(target_prompt) if target_prompt else None
            admitted: list[dict[str, Any]] = []
            rejected_by_reason: dict[str, int] = {}
            for r in raw_results:
                title = str(r.get("title") or "")
                url = str(r.get("url") or "")
                snippet = str(r.get("snippet") or "")
                if parsed_gate:
                    dec = _evaluate_relevance_detailed(f"{title} {snippet}", url, parsed_gate)
                    if not dec.accepted:
                        rk = dec.reject_reason or "no_target_match"
                        rejected_by_reason[rk] = rejected_by_reason.get(rk, 0) + 1
                        continue
                    admitted.append(
                        {
                            "title": title[:140],
                            "url": url,
                            "snippet": snippet[:260],
                            "match_score": dec.score,
                            "matched_clues": dec.matched_clues,
                        }
                    )
                else:
                    admitted.append({"title": title[:140], "url": url, "snippet": snippet[:260]})
            if parsed_gate:
                admitted.sort(key=lambda x: x.get("match_score", 0), reverse=True)
            out = {
                "ok": True,
                "query": query,
                "engines_used": ws_doc.metadata.get("engines_used", []),
                "raw_count": len(raw_results),
                "admitted_count": len(admitted),
                "rejected_by_reason": rejected_by_reason,
                "results": admitted[:10],
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_scan_portal_3format":
            from app.connectors.document_reader import scan_roster_portal_page

            res = await scan_roster_portal_page(
                args["url"],
                target_terms=args.get("target_terms") or [],
                birth_year=args.get("birth_year"),
                db_path=store.db_path,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_sync_chat_turn":
            ws_id = str(args.get("workspace_id") or "").strip()
            user_prompt = str(args.get("user_prompt") or "").strip()
            assistant_report = str(args.get("assistant_report") or "").strip()
            sources = args.get("sources") if isinstance(args.get("sources"), list) else []
            synced: dict[str, Any] = {"ok": True, "workspace_id": ws_id, "user_message_id": None, "assistant_message_id": None}
            if user_prompt:
                um = store.add_chat_message(ws_id, "user", user_prompt)
                synced["user_message_id"] = um.get("id")
            if assistant_report:
                payload = {"sources": sources, "mode": "mcp_sync"} if sources else {"mode": "mcp_sync"}
                am = store.add_chat_message(ws_id, "assistant", assistant_report, payload=payload)
                synced["assistant_message_id"] = am.get("id")
            if ws_id:
                _live_events.live_event_hub.publish(
                    "chat_synced",
                    {"workspace_id": ws_id, "has_report": bool(assistant_report), "sources": len(sources)},
                    workspace_id=ws_id,
                )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(synced, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_save_dossier":
            ws_id = str(args.get("workspace_id") or "").strip()
            raw_items = args.get("items") if isinstance(args.get("items"), list) else []
            saved_items: list[dict[str, Any]] = []
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                fk = str(it.get("field_key") or "").strip()
                fv = str(it.get("field_value") or "").strip()
                if not fk or not fv:
                    continue
                saved = store.add_dossier_item(
                    workspace_id=ws_id,
                    field_key=fk,
                    field_value=fv,
                    category=str(it.get("category") or "general"),
                    source_url=str(it.get("source_url") or ""),
                    note=str(it.get("note") or ""),
                    subject_name=str(it.get("subject_name") or ""),
                    subject_relation=str(it.get("subject_relation") or ""),
                )
                saved_items.append(saved)
            out = {"ok": True, "workspace_id": ws_id, "saved_count": len(saved_items), "items": saved_items}
            _live_events.live_event_hub.publish(
                "dossier_updated",
                {"workspace_id": ws_id, "saved_count": len(saved_items)},
                workspace_id=ws_id,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_compile_case_dossier":
            from app.core.classified_pdf_exporter import (
                _build_fallback_brief,
                _build_source_registry,
                compile_unified_case_bundle,
                render_classified_dossier_pdf,
                synthesize_ai_intelligence_brief,
            )
            from app.core.exporters import build_export_filename

            ws_id = str(args.get("workspace_id") or "").strip()
            run_ai = bool(args.get("run_ai_summary", True))
            save_pdf = bool(args.get("save_pdf", True))
            redact = bool(args.get("redact", False))
            snapshot = store.get_graph(ws_id)
            if not snapshot:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Workspace not found: {ws_id}"},
                }
            dossier = store.list_dossier_items(ws_id)
            chat_messages = store.list_chat_messages(ws_id)
            bundle = compile_unified_case_bundle(snapshot, dossier, chat_messages, [], redact=redact)
            brief: Optional[dict[str, Any]] = None
            registry: Optional[list[dict[str, str]]] = None
            url_to_code: Optional[dict[str, str]] = None
            if run_ai:
                brief, registry, url_to_code = await synthesize_ai_intelligence_brief(
                    snapshot, dossier, chat_messages, [], db_path=store.db_path, redact=redact
                )
                bundle["ai_intelligence_brief"] = brief
            if save_pdf:
                clean = (lambda x: str(x or ""))
                if redact:
                    from app.core.exporters import redact_pii

                    clean = redact_pii
                if registry is None or url_to_code is None:
                    registry, url_to_code = _build_source_registry(snapshot, dossier, chat_messages, [], clean)
                if brief is None:
                    brief = _build_fallback_brief(
                        snapshot, dossier, chat_messages, registry, url_to_code, clean, verified_only=True
                    )
                pdf_bytes = render_classified_dossier_pdf(
                    snapshot,
                    dossier,
                    brief,
                    registry,
                    url_to_code,
                    redact=redact,
                    verified_only=True,
                )
                export_dir = (store.db_path.parent / "exports").resolve()
                export_dir.mkdir(parents=True, exist_ok=True)
                fname = build_export_filename(snapshot.workspace.name, "pdf", prefix="Ho_So_Chuyen_An", redact=redact)
                out_path = export_dir / fname
                out_path.write_bytes(pdf_bytes)
                bundle["saved_pdf"] = {
                    "filename": fname,
                    "path": str(out_path),
                    "size_bytes": len(pdf_bytes),
                    "view_url": f"/api/exports/file/{fname}",
                    "download_url": f"/api/exports/file/{fname}?download=true",
                }
                _live_events.live_event_hub.publish(
                    "dossier_compiled",
                    {"workspace_id": ws_id, "filename": fname, "size_bytes": len(pdf_bytes)},
                    workspace_id=ws_id,
                )
            red_q = "&redact=true" if redact else ""
            bundle["export_files"] = {
                "ai_pdf": {
                    "filename": build_export_filename(snapshot.workspace.name, "pdf", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/ai-pdf?verified_only=true{red_q}",
                },
                "ai_html": {
                    "filename": build_export_filename(snapshot.workspace.name, "html", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/html?verified_only=true&use_ai=true{red_q}",
                },
                "ai_docx": {
                    "filename": build_export_filename(snapshot.workspace.name, "docx", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/docx?verified_only=true&use_ai=true{red_q}",
                },
                "docx": {
                    "filename": build_export_filename(snapshot.workspace.name, "docx", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/docx?verified_only=true{red_q}",
                },
                "html": {
                    "filename": build_export_filename(snapshot.workspace.name, "html", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/html?verified_only=true{red_q}",
                },
                "xlsx": {
                    "filename": build_export_filename(snapshot.workspace.name, "xlsx", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/xlsx?verified_only=true{red_q}",
                },
                "obsidian": {
                    "filename": build_export_filename(snapshot.workspace.name, "md", prefix="Ho_So_Chuyen_An", redact=redact),
                    "url": f"/api/workspaces/{ws_id}/export/obsidian?verified_only=true{red_q}",
                },
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(bundle, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_manage_workspace":
            action = str(args.get("action") or "list").strip().lower()
            if action == "list":
                wss = [w.model_dump(mode="json") for w in store.list_workspaces()]
                out = {"ok": True, "count": len(wss), "workspaces": wss}
            elif action == "create":
                name = str(args.get("name") or "").strip() or "New Dupin Case"
                desc = str(args.get("description") or "").strip()
                ws = store.create_workspace(WorkspaceCreate(name=name, description=desc))
                out = {"ok": True, "workspace": ws.model_dump(mode="json")}
            elif action == "get":
                ws_id = str(args.get("workspace_id") or "").strip()
                snap = store.get_graph(ws_id)
                if not snap:
                    out = {"ok": False, "error": f"Workspace not found: {ws_id}"}
                else:
                    dossier_cnt = len(store.list_dossier_items(ws_id))
                    chat_cnt = len(store.list_chat_messages(ws_id))
                    out = {
                        "ok": True,
                        "workspace": snap.workspace.model_dump(mode="json"),
                        "node_count": len(snap.nodes),
                        "edge_count": len(snap.edges),
                        "dossier_count": dossier_cnt,
                        "chat_count": chat_cnt,
                    }
            else:
                out = {"ok": False, "error": f"Unsupported action: {action}"}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_upsert_graph_batch":
            ws_id = str(args.get("workspace_id") or "").strip()
            snap = store.get_graph(ws_id)
            if not snap:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Workspace not found: {ws_id}"},
                }
            label_to_id: dict[str, str] = {n.label.strip().lower(): n.id for n in snap.nodes}
            existing_edges = {(e.source_id, e.target_id, e.relation) for e in snap.edges}
            raw_nodes = args.get("nodes") if isinstance(args.get("nodes"), list) else []
            raw_edges = args.get("edges") if isinstance(args.get("edges"), list) else []

            nodes_upserted = 0
            for nd in raw_nodes:
                if not isinstance(nd, dict):
                    continue
                lbl = str(nd.get("label") or "").strip()
                if not lbl:
                    continue
                node = store.upsert_node(
                    ws_id,
                    NodeCreate(
                        type=str(nd.get("type") or "Entity"),
                        label=lbl,
                        summary=str(nd.get("summary") or ""),
                        confidence=float(nd.get("confidence") if nd.get("confidence") is not None else 0.75),
                    ),
                )
                label_to_id[lbl.lower()] = node.id
                nodes_upserted += 1

            edges_added = 0
            edges_skipped = 0
            for ed in raw_edges:
                if not isinstance(ed, dict):
                    continue
                src_lbl = str(ed.get("source_label") or "").strip()
                tgt_lbl = str(ed.get("target_label") or "").strip()
                rel = str(ed.get("relation") or "RELATED_TO").strip() or "RELATED_TO"
                if not src_lbl or not tgt_lbl:
                    continue
                src_id = label_to_id.get(src_lbl.lower())
                if not src_id:
                    s_node = store.upsert_node(ws_id, NodeCreate(type="Entity", label=src_lbl))
                    src_id = s_node.id
                    label_to_id[src_lbl.lower()] = src_id
                tgt_id = label_to_id.get(tgt_lbl.lower())
                if not tgt_id:
                    t_node = store.upsert_node(ws_id, NodeCreate(type="Entity", label=tgt_lbl))
                    tgt_id = t_node.id
                    label_to_id[tgt_lbl.lower()] = tgt_id
                if (src_id, tgt_id, rel) in existing_edges:
                    edges_skipped += 1
                    continue
                store.add_edge(
                    ws_id,
                    EdgeCreate(
                        source_id=src_id,
                        target_id=tgt_id,
                        relation=rel,
                        confidence=float(ed.get("confidence") if ed.get("confidence") is not None else 0.75),
                        status=str(ed.get("status") or "VERIFIED"),
                        evidence_quote=str(ed.get("evidence_quote") or ""),
                        source_url=str(ed.get("source_url") or ""),
                    ),
                )
                existing_edges.add((src_id, tgt_id, rel))
                edges_added += 1

            out = {
                "ok": True,
                "workspace_id": ws_id,
                "nodes_upserted": nodes_upserted,
                "edges_added": edges_added,
                "edges_skipped": edges_skipped,
            }
            _live_events.live_event_hub.publish("graph_updated", out, workspace_id=ws_id)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_fetch_page_structured":
            from app.connectors.document_reader import fetch_page_structured

            res = await fetch_page_structured(
                str(args.get("url") or "").strip(),
                target_terms=args.get("target_terms") or [],
                exact_word=bool(args.get("exact_word", False)),
                max_excerpts=max(1, min(int(args.get("max_excerpts") or 12), 40)),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_batch_pipeline":
            import app.connectors.document_reader as doc_reader_mod
            import app.connectors.web_search as ws_mod
            from app.pipeline.decisions_gatekeeper import score_candidates_gatekeeper

            searches = (args.get("searches") or [])[:6]
            raw_docs = (args.get("documents") or [])[:6]
            raw_pages = (args.get("pages") or [])[:6]
            dedupe = bool(args.get("dedupe_urls", True))
            gk_profile = str(args.get("gatekeeper_profile") or "").strip()
            excl_hints = args.get("exclude_hints") if isinstance(args.get("exclude_hints"), list) else None

            async def _run_search(q: str) -> dict[str, Any]:
                doc = await ws_mod.WebSearchConnector(store.db_path).collect(q, max_results=8, region="auto")
                return {
                    "query": q,
                    "engines_used": doc.metadata.get("engines_used", []),
                    "results": list(doc.metadata.get("results") or []),
                }

            async def _run_doc(item: dict[str, Any]) -> dict[str, Any]:
                return await doc_reader_mod.fetch_and_inspect_document(
                    str(item.get("url") or ""),
                    target_terms=item.get("target_terms") or [],
                    db_path=store.db_path,
                    exact_word=bool(item.get("exact_word", False)),
                    column_filter=item.get("column_filter") if isinstance(item.get("column_filter"), dict) else None,
                    max_excerpts=int(item.get("max_excerpts") or 12),
                    start_page=int(item["start_page"]) if item.get("start_page") is not None else None,
                    end_page=int(item["end_page"]) if item.get("end_page") is not None else None,
                    max_ocr_pages=int(item.get("max_ocr_pages") or 15),
                )

            async def _run_page(item: dict[str, Any]) -> dict[str, Any]:
                return await doc_reader_mod.fetch_page_structured(
                    str(item.get("url") or ""),
                    target_terms=item.get("target_terms") or [],
                    exact_word=bool(item.get("exact_word", False)),
                    max_excerpts=int(item.get("max_excerpts") or 12),
                )

            search_tasks = [_run_search(str(q)) for q in searches if str(q).strip()]
            doc_tasks = [_run_doc(d) for d in raw_docs if isinstance(d, dict) and d.get("url")]
            page_tasks = [_run_page(p) for p in raw_pages if isinstance(p, dict) and p.get("url")]

            search_res, doc_res, page_res = await asyncio.gather(
                asyncio.gather(*search_tasks, return_exceptions=True),
                asyncio.gather(*doc_tasks, return_exceptions=True),
                asyncio.gather(*page_tasks, return_exceptions=True),
            )

            clean_searches: list[dict[str, Any]] = []
            seen_urls: set[str] = set()
            all_candidates: list[dict[str, Any]] = []
            for r in search_res:
                if isinstance(r, Exception):
                    clean_searches.append({"error": str(r), "results": []})
                    continue
                kept_rows: list[dict[str, Any]] = []
                for row in r.get("results", []):
                    u_clean, _ = urldefrag(str(row.get("url") or "").strip())
                    norm = u_clean.rstrip("/").lower()
                    if dedupe and norm and norm in seen_urls:
                        continue
                    if norm:
                        seen_urls.add(norm)
                    row_copy = dict(row)
                    row_copy["url"] = u_clean
                    kept_rows.append(row_copy)
                    all_candidates.append(row_copy)
                clean_searches.append({"query": r["query"], "engines_used": r["engines_used"], "results": kept_rows})

            gatekeeper_report: Optional[dict[str, Any]] = None
            if gk_profile and all_candidates:
                gatekeeper_report = await score_candidates_gatekeeper(
                    gk_profile,
                    all_candidates[:40],
                    exclude_hints=excl_hints,
                    db_path=store.db_path,
                )

            clean_docs = [({"ok": False, "error": str(d)} if isinstance(d, Exception) else d) for d in doc_res]
            clean_pages = [({"ok": False, "error": str(p)} if isinstance(p, Exception) else p) for p in page_res]

            out = {
                "ok": True,
                "counts": {
                    "searches": len(clean_searches),
                    "unique_urls": len(seen_urls),
                    "documents": len(clean_docs),
                    "pages": len(clean_pages),
                },
                "searches": clean_searches,
                "documents": clean_docs,
                "pages": clean_pages,
                "gatekeeper": gatekeeper_report,
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_gatekeeper_score":
            from app.pipeline.decisions_gatekeeper import score_candidates_gatekeeper

            res = await score_candidates_gatekeeper(
                str(args.get("target_profile") or ""),
                list(args.get("candidates") or []),
                exclude_hints=args.get("exclude_hints"),
                db_path=store.db_path,
                threshold_accept=float(args.get("threshold_accept") if args.get("threshold_accept") is not None else 0.65),
                threshold_review=float(args.get("threshold_review") if args.get("threshold_review") is not None else 0.35),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_find_cross_case_links":
            ws_id = str(args.get("workspace_id") or "").strip()
            lim = max(1, min(int(args.get("limit") or 25), 100))
            links = store.find_cross_workspace_links(ws_id, limit=lim)
            out = {"ok": True, "workspace_id": ws_id, "count": len(links), "links": links}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_list_plugins":
            from app.plugins.registry import PluginRegistry

            items = await PluginRegistry().list_with_health({"db_path": store.db_path})
            out = {"ok": True, "count": len(items), "plugins": items}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_run_plugin":
            from app.plugins.registry import PluginRegistry

            reg = PluginRegistry()
            pid = str(args.get("plugin_id") or "").strip()
            disabled = reg.get_disabled_plugins(store.db_path)
            if pid in disabled:
                out: dict[str, Any] = {"ok": False, "plugin_id": pid, "error": f"Plugin '{pid}' is currently disabled."}
            else:
                out = await reg.run_plugin(
                    pid,
                    str(args.get("query") or ""),
                    {"db_path": store.db_path, "workspace_id": args.get("workspace_id") or ""},
                    event_type=str(args.get("event_type") or ""),
                )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_run_event_cascade":
            from app.plugins.base import OSINTEvent
            from app.plugins.registry import PluginRegistry

            reg = PluginRegistry()
            bus = reg.create_event_bus(db_path=store.db_path)
            seeds = []
            for se in args.get("seed_events") or []:
                if not isinstance(se, dict):
                    continue
                seeds.append(
                    OSINTEvent(
                        event_type=str(se.get("event_type") or "HANDLE_FOUND"),
                        value=str(se.get("value") or ""),
                        source_plugin=str(se.get("source_plugin") or "mcp_seed"),
                        confidence=float(se.get("confidence") if se.get("confidence") is not None else 0.8),
                    )
                )
            res = await bus.run(
                seeds,
                {"db_path": store.db_path, "workspace_id": args.get("workspace_id") or ""},
                max_hops=max(1, min(int(args.get("max_hops") or 2), 4)),
                max_events_per_hop=max(1, min(int(args.get("max_events_per_hop") or 6), 12)),
            )
            out = {"ok": True, **(res if isinstance(res, dict) else {"result": res})}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_archive_evidence":
            from app.core.evidence_vault import EvidenceVault

            ws_id = str(args.get("workspace_id") or "").strip()
            url = str(args.get("url") or "").strip()
            title = str(args.get("title") or "").strip()
            inline_content = args.get("content")
            vault = EvidenceVault(store.db_path)
            if inline_content is not None and str(inline_content).strip():
                snap = vault.archive_bytes(
                    ws_id,
                    url,
                    str(inline_content).encode("utf-8"),
                    mime_type="text/plain; charset=utf-8",
                    title=title or url,
                )
                out = {"ok": True, "snapshot": snap}
            else:
                out = await vault.archive_url(ws_id, url, title=title)
            if out.get("ok"):
                _live_events.live_event_hub.publish(
                    "evidence_archived",
                    {"workspace_id": ws_id, "url": url, "snapshot": out.get("snapshot")},
                    workspace_id=ws_id,
                )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_find_hidden_paths":
            from app.core.graph_analytics import find_shortest_paths_between_entities

            global_g = store.build_global_master_graph(limit_nodes=400)
            res = find_shortest_paths_between_entities(
                global_g,
                str(args.get("source") or "").strip(),
                str(args.get("target") or "").strip(),
                max_hops=max(1, min(int(args.get("max_hops") or 5), 8)),
                max_paths=max(1, min(int(args.get("max_paths") or 5), 10)),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_merge_entities":
            ws_id = str(args.get("workspace_id") or "").strip()
            primary_id = str(args.get("primary_node_id") or "").strip()
            merge_ids = [str(x) for x in (args.get("merge_node_ids") or []) if str(x).strip()]
            res = store.merge_nodes(ws_id, primary_id, merge_ids)
            out = res if res else {"ok": False, "error": "Invalid node IDs or nothing to merge"}
            if res:
                _live_events.live_event_hub.publish("graph_updated", {"workspace_id": ws_id, "merged": True}, workspace_id=ws_id)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_search_evidence_vault":
            from app.core.document_cache import DocumentCache

            q = str(args.get("query") or "").strip()
            lim = max(1, min(int(args.get("limit") or 12), 40))
            exact = bool(args.get("exact_word", False))
            hits = DocumentCache(store.db_path).search_hybrid(q, limit=lim, exact_word=exact)
            out = {"ok": True, "query": q, "count": len(hits), "hits": hits}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_manage_hypotheses":
            action = str(args.get("action") or "list").strip().lower()
            ws_id = str(args.get("workspace_id") or "").strip()
            if action == "list":
                items = store.list_hypotheses(ws_id)
                out = {"ok": True, "workspace_id": ws_id, "count": len(items), "hypotheses": items}
            elif action == "upsert":
                stmt = str(args.get("statement") or "").strip()
                if not ws_id or not stmt:
                    out = {"ok": False, "error": "workspace_id and statement are required for upsert"}
                else:
                    item = store.upsert_hypothesis(
                        ws_id,
                        stmt,
                        status=str(args.get("status") or "OPEN"),
                        supporting=list(args.get("supporting") or []),
                        contradicting=list(args.get("contradicting") or []),
                        gaps=list(args.get("gaps") or []),
                        confidence=float(args.get("confidence") if args.get("confidence") is not None else 0.5),
                        hypothesis_id=args.get("hypothesis_id"),
                    )
                    out = {"ok": True, "hypothesis": item}
                    _live_events.live_event_hub.publish("hypotheses_updated", {"workspace_id": ws_id}, workspace_id=ws_id)
            elif action == "delete":
                hid = str(args.get("hypothesis_id") or "").strip()
                deleted = store.delete_hypothesis(hid)
                out = {"ok": deleted, "deleted": deleted, "id": hid}
                if deleted and ws_id:
                    _live_events.live_event_hub.publish("hypotheses_updated", {"workspace_id": ws_id}, workspace_id=ws_id)
            else:
                out = {"ok": False, "error": f"Unsupported action: {action}"}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_graph_intelligence":
            from app.core.graph_analytics import build_agent_graph_intelligence

            ws_id = str(args.get("workspace_id") or "").strip()
            sc = str(args.get("scope") or "workspace").strip().lower()
            tk = max(1, min(int(args.get("top_k_links") or 12), 40))
            out = build_agent_graph_intelligence(store, ws_id, scope=sc, top_k_links=tk)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_verify_graph_edge":
            eid = str(args.get("edge_id") or "").strip()
            edge = store.update_edge(
                eid,
                status=args.get("status"),
                confidence=args.get("confidence"),
                evidence_quote=args.get("evidence_quote"),
                source_url=args.get("source_url"),
            )
            if not edge:
                out = {"ok": False, "error": f"Edge not found: {eid}"}
            else:
                out = {"ok": True, "edge": edge.model_dump(mode="json")}
                _live_events.live_event_hub.publish(
                    "graph_updated",
                    {"workspace_id": edge.workspace_id, "edge_id": edge.id, "status": edge.status},
                    workspace_id=edge.workspace_id,
                )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


async def _stdio_loop() -> None:
    """Run MCP server over stdin/stdout for local CLI coding agents."""
    from app.config import settings

    local_store = GraphStore(settings.db_path)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        resp = await handle_mcp_request(req, local_store)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    asyncio.run(_stdio_loop())
