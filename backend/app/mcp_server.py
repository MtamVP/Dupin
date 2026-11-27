"""Model Context Protocol (MCP) JSON-RPC 2.0 Server for external AI Agents (Antigravity, Claude Code, Codex)."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from app.agents.critic import CriticVerifierAgent
from app.agents.reader import ReaderAgent
from app.agents.resolver import EntityResolutionAgent
from app.connectors.web_fetcher import ingest_manual_snippet
from app.connectors.web_search import DorkRequest, generate_smart_dorks
from app.core.graph_store import GraphStore
from app.core.schemas import EdgeCreate, NodeCreate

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
        "description": "Dupin v3 2-table cached deep document reader (PDF/XLSX/HTML/OCR) with 503/403 stale fallback and Local Evidence Snapshot (±10 lines + pinned column headers).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "target_terms": {"type": "array", "items": {"type": "string"}},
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
        "description": "Compile ALL investigation data of a workspace (entire chat history + MCP reports + Dossier + 8D Knowledge Graph + source registry) into a single Unified Case Bundle for AI/MCP synthesis, plus ready-to-download export links named after the investigation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_id": {"type": "string"},
                "run_ai_summary": {"type": "boolean", "default": False},
                "redact": {"type": "boolean", "default": False},
            },
            "required": ["workspace_id"],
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
    t0 = _time.perf_counter()
    if is_tool_call:
        raw_args = json.dumps(params.get("arguments") or {}, ensure_ascii=False)
        print(f"[MCP LIVE ▶] {tool_name} | args={raw_args[:240]}", file=sys.stderr, flush=True)

    resp = await _dispatch_mcp_request(request, store)

    if is_tool_call:
        elapsed_ms = int((_time.perf_counter() - t0) * 1000)
        summary = "error" if "error" in resp else "ok"
        try:
            txt = resp.get("result", {}).get("content", [{}])[0].get("text", "")
            parsed_out = json.loads(txt) if txt else {}
            if isinstance(parsed_out, dict):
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
        except Exception:
            pass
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
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
            }

        if tool_name == "dupin_compile_case_dossier":
            from app.core.classified_pdf_exporter import (
                compile_unified_case_bundle,
                synthesize_ai_intelligence_brief,
            )
            from app.core.exporters import build_export_filename

            ws_id = str(args.get("workspace_id") or "").strip()
            run_ai = bool(args.get("run_ai_summary", False))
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
            if run_ai:
                brief, _, _ = await synthesize_ai_intelligence_brief(
                    snapshot, dossier, chat_messages, [], db_path=store.db_path, redact=redact
                )
                bundle["ai_intelligence_brief"] = brief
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
