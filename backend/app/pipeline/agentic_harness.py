"""Dupin v3 Phase 4 — Model-Agnostic Agentic OSINT Harness, Atomic Detective Tools & Trajectory Logger.

Implements the Dupin v3 North Star (DUPIN_MASTER_PLAN.md):
- LLM acts as a bounded tactical detective (`Think -> Call Tool -> Observe -> Decide`, max 4-6 steps)
  operating strictly through Structured JSON Output + L2-compressed Working Memory.
- Works seamlessly with ANY LLM (local Ollama 4B-7B on 8GB VRAM, Gemini Pool, OpenAI, or MCP client)
  while guaranteeing ZERO Cloud-AI calls when `is_zero_cloud_ai_mode()` is active.
- Provides optional `GeminiDecisionArbiter` (`gemini-decision-1` calibrated probabilities 0.01..0.99)
  for gray-zone L2.5 triage and escalation gating when Cloud mode is active.
- Logs PII-redacted successful reasoning trajectories to `backend/data/trajectories.jsonl` (gitignored)
  for optional Phase 5 QLoRA distillation.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import quote

import httpx

from app.connectors.document_reader import fetch_and_inspect_document, scan_roster_portal_page
from app.connectors.username_recon import scan_username_profiles
from app.connectors.web_search import WebSearchConnector
from app.core.anchor_decoder import decode_high_entropy_anchors
from app.core.document_cache import DocumentCache, build_evidence_snapshot
from app.core.exporters import redact_pii
from app.core.key_pool import IntegrationStore, is_zero_cloud_ai_mode
from app.core.llm_provider import GeminiProvider, OllamaProvider
from app.pipeline.layer2_gatekeeper import OuterGatekeeper
from app.pipeline.models import InvestigationContext
from app.pipeline.query_planner import build_selectivity_query_plan


AGENTIC_SYSTEM_PROMPT = """You are Dupin, a disciplined public-OSINT detective agent operating inside a strict Model Harness.
Follow these general reasoning principles (domain-agnostic, never fabricate):
1. Selectivity-First: prefer Tier 0 unique anchors (ID, email, phone, handle) or bounded List-Emitting containers over broad web queries. For Profile-Emitting private companies, cross-search public profiles instead of hunting non-existent employee rosters.
2. Disjoint-Context Partitioning: NEVER blindly AND separate life stages (e.g. previous org + current org) in one query.
3. Historical Gaps: If stage T has no live web hits, consider `search_wayback_cdx` or search stage T+1 documents that cite stage T origin (admissions, CVs, bios). If still no digitized trace exists, stop and report honestly.
4. Anti-Silent-Drift: When working from a 2-word partial name and >=2 candidates match, STOP and ask the user via Co-Steer rather than guessing.
5. Adversarial / Deception Cross-Verification: Treat self-reported social-media bio/OCR claims as high-prior hypotheses, NOT absolute truth. Always cross-verify against independent official records (.edu.vn, press, registries); if a conflict appears, prefer verified official records and stop or pivot rather than trusting a potentially spoofed bio.
6. Use L2 Rejection Telemetry: Inspect `l2_rejected_by_reason` (e.g. `dob_mismatch_veto`, `no_target_match`) to diagnose why prior queries missed and adapt your next query/tool instead of repeating similar searches.
7. Query Hygiene & PDF Table Fallback: NEVER chain `OR` operators in `search_web` (Serper free tier degrades `OR` chains into strict AND — send separate focused queries instead). If an exact `"DD/MM/YYYY"` query yields 0 hits on a PDF roster, try `"DD/MM" YYYY` to catch PDF tables where the last year digit is clipped into the adjacent column (e.g. `28/04/200Kinh`).

Available tools:
- `search_web`: {"query": "<search query>", "max_results": 12}
- `scan_portal_3format`: {"url": "<https://...>", "target_terms": ["..."], "birth_year": 2007}
- `read_doc_cached`: {"url": "<https://...>", "target_terms": ["..."]}
- `search_wayback_cdx`: {"url_or_domain": "<domain or url>", "from_year": 2014, "to_year": 2020}
- `scan_username_maigret`: {"handle": "<username>", "hint": "<org or name>"}
- `decode_anchors`: {"text": "<snippet containing IDs/emails>"}

Reply ONLY with valid JSON (no prose outside JSON):
{
  "thought": "Brief tactical reasoning for this step",
  "missing_clue": "What key fact is still missing (or empty if done)",
  "tool": "one of the tool names above, or 'none' if stopping",
  "args": {},
  "stop": false
}
"""


async def search_wayback_cdx_prefix(
    url_or_domain: str,
    *,
    from_year: Optional[int] = None,
    to_year: Optional[int] = None,
    limit: int = 12,
    timeout: float = 8.0,
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """General-purpose Wayback Machine CDX prefix search to recover deleted/historical public URLs."""
    clean = (url_or_domain or "").strip()
    if not clean:
        return {"ok": False, "query": clean, "snapshots": [], "error": "Empty url_or_domain"}

    target_pattern = clean if "*" in clean else (f"{clean}/*" if "/" not in clean.replace("https://", "").replace("http://", "") else clean)
    params: dict[str, Any] = {
        "url": target_pattern,
        "output": "json",
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": "statuscode:200",
        "collapse": "urlkey",
        "limit": max(1, min(limit, 30)),
    }
    if from_year:
        params["from"] = str(from_year)
    if to_year:
        params["to"] = str(to_year)

    cdx_url = "https://web.archive.org/cdx/search/cdx"
    try:
        if client is not None:
            resp = await client.get(cdx_url, params=params, timeout=timeout)
        else:
            async with httpx.AsyncClient(timeout=timeout, verify=False) as temp_c:
                resp = await temp_c.get(cdx_url, params=params)
        if resp.status_code != 200:
            return {"ok": False, "query": clean, "snapshots": [], "error": f"HTTP {resp.status_code}"}
        rows = resp.json()
        if not isinstance(rows, list) or len(rows) <= 1:
            return {"ok": True, "query": clean, "snapshots": []}
        snapshots: list[dict[str, str]] = []
        for row in rows[1:]:
            if not isinstance(row, list) or len(row) < 4:
                continue
            ts, orig, code, mime = str(row[0]), str(row[1]), str(row[2]), str(row[3])
            snapshots.append(
                {
                    "timestamp": ts,
                    "original_url": orig,
                    "archived_url": f"https://web.archive.org/web/{ts}/{quote(orig, safe=':/?&=%')}",
                    "status_code": code,
                    "mimetype": mime,
                }
            )
        return {"ok": True, "query": clean, "snapshots": snapshots}
    except Exception as exc:
        return {"ok": False, "query": clean, "snapshots": [], "error": str(exc)[:140]}


class AtomicDetectiveToolbox:
    """Generic, domain-agnostic OSINT tools shared by the Agentic Harness and MCP Server.

    Every tool output is filtered through L2 `OuterGatekeeper` and backed by Phase 1 `DocumentCache`.
    """

    def __init__(
        self,
        *,
        ctx: InvestigationContext,
        gatekeeper: OuterGatekeeper,
        db_path: str | Path,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.ctx = ctx
        self.gatekeeper = gatekeeper
        self.db_path = Path(db_path)
        self.client = client
        self.ws_conn = WebSearchConnector(self.db_path)
        self.doc_cache = DocumentCache(self.db_path)
        self.executed_calls: list[dict[str, Any]] = []

    async def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch an atomic tool call safely and return a compact, L2-sanitized observation."""
        t = (tool_name or "").strip().lower()
        args = args if isinstance(args, dict) else {}

        if t == "search_web":
            q = str(args.get("query") or "").strip()
            max_res = min(int(args.get("max_results") or 12), 20)
            if not q:
                return {"ok": False, "error": "Missing query"}
            ws_doc = await self.ws_conn.collect(q, client=self.client, max_results=max_res, region=self.ctx.region)
            admitted = 0
            top_hits: list[dict[str, Any]] = []
            for r in ws_doc.metadata.get("results", []):
                kept = self.gatekeeper.evaluate_candidate(
                    r.get("title", ""),
                    r.get("url", ""),
                    r.get("snippet", ""),
                    consensus_score=int(r.get("consensus_score", 0)),
                )
                if kept:
                    admitted += 1
                    top_hits.append(
                        {
                            "title": str(r.get("title", ""))[:100],
                            "url": str(r.get("url", "")),
                            "snippet": str(r.get("snippet", ""))[:180],
                        }
                    )
            obs = {
                "ok": True,
                "tool": "search_web",
                "query": q,
                "engines": ws_doc.metadata.get("engines_used", []),
                "raw_count": len(ws_doc.metadata.get("results", [])),
                "l2_admitted": admitted,
                "top_hits": top_hits[:6],
            }
            self.executed_calls.append({"tool": t, "args": args, "admitted": admitted})
            return obs

        if t == "read_doc_cached":
            url = str(args.get("url") or "").strip()
            terms = [str(x) for x in (args.get("target_terms") or [self.ctx.target_name]) if str(x).strip()]
            res = await fetch_and_inspect_document(
                url, target_terms=terms, timeout=10.0, client=self.client, db_path=self.db_path
            )
            excerpts = res.get("excerpts") or []
            if res.get("ok") and excerpts:
                self.gatekeeper.evaluate_candidate(
                    res.get("header_hint") or url,
                    url,
                    excerpts[0].get("line", ""),
                    force_keep=True,
                    consensus_score=3,
                    mirror_boost_label="Đọc sâu tài liệu (Cached)",
                )
            snap = None
            cached = self.doc_cache.get_best_snapshot_entry(url, terms)
            if cached:
                snap = build_evidence_snapshot(
                    cached["extracted_text"], terms, column_headers=(cached.get("metadata") or {}).get("column_headers"), window=5
                )
            obs = {
                "ok": bool(res.get("ok")),
                "tool": "read_doc_cached",
                "url": url,
                "cache_hit": bool(res.get("cache_hit")),
                "stale_fallback": bool(res.get("served_from_stale_cache")),
                "excerpts": [e.get("line", "")[:180] for e in excerpts[:4]],
                "column_headers": (snap or {}).get("column_headers", []),
            }
            self.executed_calls.append({"tool": t, "args": args, "admitted": len(excerpts)})
            return obs

        if t == "scan_portal_3format":
            url = str(args.get("url") or "").strip()
            terms = [str(x) for x in (args.get("target_terms") or [self.ctx.target_name]) if str(x).strip()]
            byear = args.get("birth_year") or self.ctx.parsed.get("birth_year")
            res = await scan_roster_portal_page(
                url,
                target_terms=terms,
                birth_year=int(byear) if str(byear or "").isdigit() else None,
                db_path=self.db_path,
                timeout=10.0,
                client=self.client,
            )
            hits = (res.get("html_excerpts") or []) + (res.get("ocr_excerpts") or [])
            for h in hits[:3]:
                self.gatekeeper.evaluate_candidate(
                    res.get("title") or url,
                    url,
                    h.get("line", ""),
                    force_keep=True,
                    consensus_score=4,
                    mirror_boost_label="Quét cổng 3 định dạng",
                )
            obs = {
                "ok": bool(res.get("ok")),
                "tool": "scan_portal_3format",
                "url": url,
                "title": res.get("title", ""),
                "attachments": (res.get("attachments") or [])[:4],
                "matched_lines": [h.get("line", "")[:180] for h in hits[:4]],
                "cache_hits": int(res.get("cache_hits", 0)),
            }
            self.executed_calls.append({"tool": t, "args": args, "admitted": len(hits)})
            return obs

        if t == "search_wayback_cdx":
            target = str(args.get("url_or_domain") or "").strip()
            f_yr = args.get("from_year")
            t_yr = args.get("to_year")
            res = await search_wayback_cdx_prefix(
                target,
                from_year=int(f_yr) if str(f_yr or "").isdigit() else None,
                to_year=int(t_yr) if str(t_yr or "").isdigit() else None,
                client=self.client,
            )
            obs = {
                "ok": bool(res.get("ok")),
                "tool": "search_wayback_cdx",
                "query": target,
                "snapshots": (res.get("snapshots") or [])[:8],
            }
            self.executed_calls.append({"tool": t, "args": args, "admitted": len(obs["snapshots"])})
            return obs

        if t == "scan_username_maigret":
            handle = str(args.get("handle") or "").strip().lstrip("@")
            hint = str(args.get("hint") or self.ctx.target_name).strip()
            if not handle or len(handle) < 3:
                return {"ok": False, "error": "Invalid handle"}
            scan = await scan_username_profiles(
                handle, target_hints=[hint] if hint else [], recursive_depth=1, client=self.client
            )
            admitted = 0
            verified_profiles: list[dict[str, Any]] = []
            for p in scan.get("profiles", scan.get("found_profiles", [])):
                if p.get("status") != "FOUND":
                    continue
                kept = self.gatekeeper.evaluate_candidate(
                    f"{p.get('platform', '')} profile: {handle}",
                    p.get("url", ""),
                    f"{p.get('bio', '')} {p.get('display_name', '')} {hint}",
                )
                if kept:
                    admitted += 1
                    verified_profiles.append(
                        {"platform": p.get("platform"), "url": p.get("url"), "confidence": p.get("confidence")}
                    )
            obs = {
                "ok": True,
                "tool": "scan_username_maigret",
                "handle": handle,
                "raw_found": len(scan.get("profiles", scan.get("found_profiles", []))),
                "l2_admitted": admitted,
                "profiles": verified_profiles[:6],
            }
            self.executed_calls.append({"tool": t, "args": args, "admitted": admitted})
            return obs

        if t == "decode_anchors":
            txt = str(args.get("text") or "")
            dec = decode_high_entropy_anchors(txt)
            obs = {
                "ok": True,
                "tool": "decode_anchors",
                "student_ids": dec.get("student_ids", []),
                "emails": dec.get("emails", []),
                "doc_numbers": dec.get("doc_numbers", []),
                "class_codes": dec.get("class_codes", []),
            }
            self.executed_calls.append({"tool": t, "args": {"len": len(txt)}, "admitted": len(obs["student_ids"])})
            return obs

        return {"ok": False, "error": f"Unknown tool: {tool_name}"}


class GeminiDecisionArbiter:
    """Optional `gemini-decision-1` Calibrated Probability Arbiter (0 output tokens, ~200ms).

    Strictly disabled in `Zero Cloud-AI` mode. Classifies gray-zone candidates (score 1..3)
    into `promote` (p >= 0.80), `co_steer` (0.35 <= p < 0.80), or `reject` (p < 0.35).
    """

    def __init__(self, db_path: str | Path) -> None:
        self.int_store = IntegrationStore(db_path)

    def is_available(self) -> bool:
        cfg = self.int_store.get_local_config()
        if is_zero_cloud_ai_mode(cfg.active_mode):
            return False
        return any(k.get("enabled") for k in self.int_store.list_keys("gemini"))

    async def score_gray_zone_candidates(
        self,
        *,
        target_summary: str,
        candidates: list[dict[str, Any]],
        client: Optional[httpx.AsyncClient] = None,
    ) -> list[dict[str, Any]]:
        """Score gray-zone candidates via Gemini Decisions API; returns calibrated verdicts or empty if disabled."""
        if not candidates or not self.is_available():
            return []
        key_obj = self.int_store.acquire_key("gemini")
        if not key_obj or not key_obj.get("api_key"):
            return []

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-decision-1:decide?key={key_obj['api_key']}"
        )
        questions = [
            {
                "id": f"cand_{i}",
                "question": (
                    f"Does candidate #{i} refer to the SAME real-world person as the target?\n"
                    f"Candidate Title: {c.get('title', '')[:120]}\n"
                    f"Candidate Snippet: {c.get('snippet', '')[:220]}"
                ),
                "type": "noul",
            }
            for i, c in enumerate(candidates[:15])
        ]
        payload = {
            "context": f"Target Profile:\n{target_summary[:1200]}",
            "questions": questions,
        }
        try:
            if client is not None:
                resp = await client.post(url, json=payload, timeout=8.0)
            else:
                async with httpx.AsyncClient(timeout=8.0) as temp_c:
                    resp = await temp_c.post(url, json=payload)
            if resp.status_code != 200:
                return []
            body = resp.json()
            raw_results = body.get("results") or body.get("decisions") or []
            verdicts: list[dict[str, Any]] = []
            for idx, item in enumerate(raw_results):
                if idx >= len(candidates):
                    break
                prob = float(item.get("probability", item.get("yes_probability", 0.5)))
                action = "promote" if prob >= 0.80 else ("co_steer" if prob >= 0.35 else "reject")
                verdicts.append(
                    {
                        "url": candidates[idx].get("url", ""),
                        "probability": round(prob, 4),
                        "action": action,
                    }
                )
            return verdicts
        except Exception:
            return []


class TrajectoryLogger:
    """Appends PII-redacted successful Agentic trajectories to a gitignored JSONL file for Phase 5 QLoRA."""

    def __init__(self, log_path: Optional[str | Path] = None) -> None:
        default_path = Path(__file__).resolve().parents[2] / "data" / "trajectories.jsonl"
        self.log_path = Path(log_path) if log_path else default_path

    def record(self, *, prompt: str, playbook: str, steps: list[dict[str, Any]], admitted_count: int) -> None:
        if admitted_count <= 0 or not steps:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": round(time.time(), 2),
            "playbook": playbook,
            "prompt_redacted": redact_pii(prompt)[:300],
            "steps": [
                {
                    "thought": redact_pii(str(s.get("thought", "")))[:240],
                    "missing_clue": redact_pii(str(s.get("missing_clue", "")))[:120],
                    "tool": str(s.get("tool", "")),
                    "admitted": int((s.get("observation") or {}).get("l2_admitted", 0)),
                }
                for s in steps
            ],
            "admitted_count": admitted_count,
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _parse_agent_json_decision(raw_text: str) -> Optional[dict[str, Any]]:
    """Robustly extract a structured JSON action from small 4B-7B or large LLM output."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    # Strip markdown code fences if present
    m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if m_fence:
        cleaned = m_fence.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            cleaned = cleaned[start : end + 1]
    try:
        obj = json.loads(cleaned)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    return {
        "thought": str(obj.get("thought") or "").strip(),
        "missing_clue": str(obj.get("missing_clue") or "").strip(),
        "tool": str(obj.get("tool") or "none").strip(),
        "args": obj.get("args") if isinstance(obj.get("args"), dict) else {},
        "stop": bool(obj.get("stop", False)),
    }


@dataclass
class AgenticRunReport:
    """Structured audit report of a bounded Model-Agnostic Agentic OSINT loop."""

    mode_used: str
    playbook: str
    steps_executed: int = 0
    stop_reason: str = "completed"
    information_deficit: bool = False
    steps: list[dict[str, Any]] = field(default_factory=list)
    decision_verdicts: list[dict[str, Any]] = field(default_factory=list)


class AgenticOSINTHarness:
    """Bounded Model-Agnostic Detective Loop (`Think -> Tool -> Observe -> Decide`)."""

    def __init__(
        self,
        *,
        ctx: InvestigationContext,
        gatekeeper: OuterGatekeeper,
        db_path: str | Path,
        max_steps: int = 4,
        llm_fn: Optional[Callable[[str, str], Awaitable[str]]] = None,
        client: Optional[httpx.AsyncClient] = None,
        trajectory_log_path: Optional[str | Path] = None,
    ) -> None:
        self.ctx = ctx
        self.gatekeeper = gatekeeper
        self.db_path = Path(db_path)
        self.max_steps = max(1, min(max_steps, 6))
        self.llm_fn = llm_fn
        self.client = client
        self.toolbox = AtomicDetectiveToolbox(
            ctx=ctx, gatekeeper=gatekeeper, db_path=self.db_path, client=client
        )
        self.trajectory_logger = TrajectoryLogger(trajectory_log_path)

    async def _call_llm(self, user_state_prompt: str) -> tuple[str, str]:
        """Call injected llm_fn, local Ollama (Zero Cloud-AI safe), or Gemini Pool."""
        if self.llm_fn is not None:
            return await self.llm_fn(AGENTIC_SYSTEM_PROMPT, user_state_prompt), "injected_llm"

        int_store = IntegrationStore(self.db_path)
        local_cfg = int_store.get_local_config()
        if is_zero_cloud_ai_mode(local_cfg.active_mode):
            if local_cfg.active_mode == "metasearch_only":
                return "", "zero_key_deterministic"
            txt = await OllamaProvider(local_cfg.ollama_base_url, local_cfg.ollama_model).generate(
                user_state_prompt, system=AGENTIC_SYSTEM_PROMPT
            )
            return txt, f"ollama_local:{local_cfg.ollama_model}"

        active_keys = [k for k in int_store.list_keys("gemini") if k.get("enabled")]
        max_k = max(1, min(len(active_keys), 6))
        tried_ids: set[str] = set()
        model_chain = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.1-flash-lite")
        for _ in range(max_k):
            key_obj = int_store.acquire_key("gemini")
            if not key_obj or not key_obj.get("api_key") or key_obj["id"] in tried_ids:
                break
            tried_ids.add(key_obj["id"])
            for mdl in model_chain:
                try:
                    txt = await GeminiProvider(key_obj["api_key"], mdl, timeout=20.0).generate(
                        user_state_prompt, system=AGENTIC_SYSTEM_PROMPT, temperature=0.1
                    )
                    if txt:
                        return txt, f"gemini_pool:{mdl}"
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    if code in (400, 404, 503):
                        continue
                    if code == 429 and mdl != model_chain[-1]:
                        continue
                    int_store.report_key_error(
                        key_obj["id"], is_rate_limit=(code == 429), auto_disable=(code in (401, 403, 429))
                    )
                    break
                except Exception:
                    continue

        # Fallback to Ollama if no cloud key configured
        try:
            txt = await OllamaProvider(local_cfg.ollama_base_url, local_cfg.ollama_model).generate(
                user_state_prompt, system=AGENTIC_SYSTEM_PROMPT
            )
            return txt, f"ollama_fallback:{local_cfg.ollama_model}"
        except Exception:
            return "", "zero_key_deterministic"

    def _build_compressed_working_memory(self, plan_summary: dict[str, Any], history: list[dict[str, Any]]) -> str:
        """Build a tight, L2-sanitized working-memory snapshot safe for 4B-7B small-model context windows."""
        top_sources = [
            {
                "title": s.get("title", "")[:80],
                "url": s.get("url", ""),
                "score": s.get("match_score", 0),
                "clues": s.get("matched_clues", [])[:4],
                "deep_inspected": bool(s.get("deep_inspected")),
            }
            for s in sorted(self.gatekeeper.ranked_sources, key=lambda x: x.get("match_score", 0), reverse=True)[:5]
        ]
        anchors = self.ctx.anchors or {}
        state = {
            "target_name": self.ctx.target_name,
            "birth_date": self.ctx.parsed.get("birth_date"),
            "birth_year": self.ctx.parsed.get("birth_year"),
            "organizations": self.ctx.parsed.get("organizations", [])[:5],
            "locations": self.ctx.parsed.get("locations", [])[:3],
            "aliases": self.ctx.parsed.get("aliases", [])[:4],
            "negative_keywords": self.ctx.parsed.get("negative_keywords", [])[:5],
            "decoded_anchors": {
                "student_ids": [s.get("student_id") for s in anchors.get("student_ids", [])[:3]],
                "emails": [e.get("email") for e in anchors.get("emails", [])[:2]],
                "class_codes": anchors.get("class_codes", [])[:3],
            },
            "playbook": plan_summary["recommended_playbook"],
            "name_mode": plan_summary["name_mode"],
            "context_groups": plan_summary["context_groups"],
            "l2_rejected_by_reason": dict(self.gatekeeper.telemetry.rejected_by_reason),
            "current_top_l2_sources": top_sources,
            "steps_taken": [
                {
                    "step": idx + 1,
                    "tool": h["tool"],
                    "args": h["args"],
                    "admitted": (h.get("observation") or {}).get("l2_admitted", 0),
                }
                for idx, h in enumerate(history)
            ],
            "remaining_steps": self.max_steps - len(history),
        }
        return json.dumps(state, ensure_ascii=False)

    async def run(self) -> AgenticRunReport:
        """Execute the bounded Agentic Detective loop with Anti-Silent-Drift & Trajectory Logging."""
        plan = build_selectivity_query_plan(self.ctx.parsed, self.ctx.anchors, self.ctx.phone_candidates)
        if plan.information_deficit:
            return AgenticRunReport(
                mode_used="deficit_guard",
                playbook=plan.recommended_playbook,
                steps_executed=0,
                stop_reason="information_deficit_need_more_clues",
                information_deficit=True,
            )

        plan_summary = {
            "recommended_playbook": plan.recommended_playbook,
            "name_mode": plan.name_classification.mode,
            "context_groups": plan.context_groups,
        }
        report = AgenticRunReport(mode_used="pending", playbook=plan.recommended_playbook)
        seen_tool_calls: set[str] = set()

        for _ in range(self.max_steps):
            mem = self._build_compressed_working_memory(plan_summary, report.steps)
            raw_reply, mode_used = await self._call_llm(mem)
            report.mode_used = mode_used
            if not raw_reply:
                report.stop_reason = "no_llm_available"
                break

            decision = _parse_agent_json_decision(raw_reply)
            if not decision:
                # 1-shot JSON self-repair retry for small local models (4B-7B)
                repair_prompt = (
                    f"{mem}\n\nYour previous reply was not valid JSON. "
                    'Reply ONLY with a single JSON object: {"thought":"...","missing_clue":"...","tool":"search_web|read_doc_cached|scan_portal_3format|search_wayback_cdx|scan_username_maigret|decode_anchors|none","args":{},"stop":false}'
                )
                repaired_raw, mode_used = await self._call_llm(repair_prompt)
                report.mode_used = mode_used
                decision = _parse_agent_json_decision(repaired_raw)
                if not decision:
                    report.stop_reason = "invalid_json_output"
                    break

            if decision["stop"] or decision["tool"].lower() in ("none", "stop", ""):
                report.steps.append({**decision, "observation": {"stopped": True}})
                report.steps_executed = len(report.steps)
                report.stop_reason = "agent_satisfied"
                break

            call_sig = f"{decision['tool']}::{json.dumps(decision['args'], sort_keys=True, ensure_ascii=False)}"
            if call_sig in seen_tool_calls:
                report.stop_reason = "duplicate_tool_call_prevented"
                break
            seen_tool_calls.add(call_sig)

            obs = await self.toolbox.execute(decision["tool"], decision["args"])
            report.steps.append({**decision, "observation": obs})
            report.steps_executed = len(report.steps)

        # Log anonymized successful trajectory for optional Phase 5 QLoRA distillation
        if self.gatekeeper.ranked_sources and report.steps:
            self.trajectory_logger.record(
                prompt=self.ctx.raw_prompt,
                playbook=report.playbook,
                steps=report.steps,
                admitted_count=len(self.gatekeeper.ranked_sources),
            )
        return report
