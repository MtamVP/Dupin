"""Layer 2 Gatekeeper Batch Scorer powered by Google `gemini-decision-1` (0 output tokens)
with seamless offline deterministic fallback (`local_layer2_gatekeeper`).
"""

from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from app.core.key_pool import IntegrationStore, is_zero_cloud_ai_mode
from app.core.normalizer import normalize_text
from app.pipeline.layer1_intake import parse_user_prompt
from app.pipeline.layer2_gatekeeper import _evaluate_relevance_detailed

DECISIONS_API_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"

_AUTHORITATIVE_HOST_HINTS: tuple[str, ...] = (
    ".gov.vn",
    ".edu.vn",
    "orcid.org",
    "openalex.org",
    "pubmed.ncbi.nlm.nih.gov",
    "masothue.com",
    "dauthau.asia",
)

_ANCHOR_MST_ORCID_RE = re.compile(r"\b(?:\d{4}-\d{4}-\d{4}-\d{3}[\dX]|\d{10}(?:-\d{3})?)\b")


def _extract_direct_profile_anchors(target_profile: str, parsed: dict[str, Any]) -> list[str]:
    """Extract compact normalized anchors from structured `|` / `;` profiles alongside Layer 1 clues."""
    anchors: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        norm = normalize_text(raw)
        if norm and len(norm) >= 4 and norm not in seen:
            seen.add(norm)
            anchors.append(norm)

    if parsed.get("target_name"):
        _add(str(parsed["target_name"]))
    for m in _ANCHOR_MST_ORCID_RE.findall(target_profile or ""):
        _add(m)
    for seg in re.split(r"[|;\n,]+", target_profile or ""):
        clean = re.sub(
            r"^(?:ttut|pgs\.?ts\.?ds|gs\.?ts\.?ds|pgs\.?ts|gs\.?ts|ts\.?ds|ths|ncvcc|ông|bà)\s+",
            "",
            seg.strip(),
            flags=re.IGNORECASE,
        )
        if 4 <= len(clean) <= 80:
            _add(clean)
    return anchors


def _build_decisions_input(
    target_profile: str,
    exclude_hints: list[str],
    candidates: list[dict[str, Any]],
) -> str:
    """Format compact single-pass context for `gemini-decision-1`."""
    lines: list[str] = [f"TARGET PROFILE: {target_profile.strip()}"]
    if exclude_hints:
        lines.append("EXCLUDE HINTS (disqualifying homonyms/noise): " + "; ".join(exclude_hints))
    lines.append("")
    lines.append("CANDIDATES:")
    for idx, c in enumerate(candidates):
        cid = str(c.get("id") or f"c{idx}")
        title = str(c.get("title") or "").strip()[:140]
        url = str(c.get("url") or "").strip()[:180]
        body = str(c.get("snippet") or c.get("text") or "").strip()[:420]
        lines.append(f"[{idx}] id={cid} | title={title} | url={url} | text={body}")
    return "\n".join(lines)


def _partition_and_sort(
    scored: list[dict[str, Any]],
    *,
    engine_used: str,
    fallback_reason: str = "",
) -> dict[str, Any]:
    scored_sorted = sorted(scored, key=lambda x: (-float(x.get("score") or 0.0), int(x.get("index", 0))))
    accepted = [item for item in scored_sorted if item["verdict"] == "ACCEPT"]
    review = [item for item in scored_sorted if item["verdict"] == "REVIEW"]
    rejected = [item for item in scored_sorted if item["verdict"] == "REJECT"]
    out: dict[str, Any] = {
        "ok": True,
        "engine_used": engine_used,
        "counts": {
            "total": len(scored_sorted),
            "accepted": len(accepted),
            "review": len(review),
            "rejected": len(rejected),
        },
        "accepted": accepted,
        "review": review,
        "rejected": rejected,
        "scored": scored_sorted,
    }
    if fallback_reason:
        out["fallback_reason"] = fallback_reason
    return out


def _score_deterministic(
    target_profile: str,
    candidates: list[dict[str, Any]],
    exclude_hints: list[str],
    threshold_accept: float,
    threshold_review: float,
    fallback_reason: str = "",
) -> dict[str, Any]:
    """Deterministic zero-cost Layer 2 Gatekeeper fallback."""
    parsed = parse_user_prompt(target_profile or "")
    existing_neg = list(parsed.get("negative_keywords") or [])
    for hint in exclude_hints:
        clean_h = str(hint or "").strip()
        if clean_h and clean_h not in existing_neg:
            existing_neg.append(clean_h)
    parsed["negative_keywords"] = existing_neg

    direct_anchors = _extract_direct_profile_anchors(target_profile, parsed)
    norm_excludes = [normalize_text(h) for h in exclude_hints if normalize_text(h)]

    scored: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates):
        cid = str(cand.get("id") or f"c{idx}")
        title = str(cand.get("title") or "").strip()
        url = str(cand.get("url") or "").strip()
        snippet = str(cand.get("snippet") or cand.get("text") or "").strip()
        blob = f"{title} {snippet}".strip()
        combined_norm = normalize_text(f"{blob} {url}")

        # Direct exclude hint check even when target_profile used compact pipe formatting
        excluded_hit = next((ex for ex in norm_excludes if ex and ex in combined_norm), "")
        dec = _evaluate_relevance_detailed(blob, url, parsed) if not excluded_hit else None

        if excluded_hit or (dec is not None and not dec.accepted):
            reason = f"exclude_hint:{excluded_hit}" if excluded_hit else (dec.reject_reason if dec else "rejected")
            # Fallback direct anchor rescue only if NOT excluded by negative/temporal veto
            if not excluded_hit and dec is not None and dec.reject_reason in ("", "no_target_match", "low_relevance"):
                matched_direct = [a for a in direct_anchors if a in combined_norm]
                if matched_direct:
                    raw_score = min(12.0, float(len(matched_direct) * 3))
                    cal_score = min(0.98, round(0.35 + raw_score * 0.052, 4))
                    verdict = (
                        "ACCEPT"
                        if cal_score >= threshold_accept
                        else ("REVIEW" if cal_score >= threshold_review else "REJECT")
                    )
                    is_auth = any(h in url.lower() for h in _AUTHORITATIVE_HOST_HINTS)
                    epistemic = "SỰ THẬT" if (is_auth or cal_score >= 0.80) else ("SUY LUẬN" if verdict != "REJECT" else "CẦN XÁC MINH")
                    scored.append(
                        {
                            "index": idx,
                            "id": cid,
                            "title": title[:140],
                            "url": url,
                            "snippet": snippet[:240],
                            "score": cal_score,
                            "confidence": cal_score,
                            "verdict": verdict,
                            "epistemic_hint": epistemic,
                            "matched_clues": matched_direct[:6],
                            "reason": "direct_anchor_match",
                        }
                    )
                    continue

            scored.append(
                {
                    "index": idx,
                    "id": cid,
                    "title": title[:140],
                    "url": url,
                    "snippet": snippet[:240],
                    "score": 0.0,
                    "confidence": 0.9,
                    "verdict": "REJECT",
                    "epistemic_hint": "CẦN XÁC MINH",
                    "matched_clues": [],
                    "reason": reason or "no_target_match",
                }
            )
            continue

        assert dec is not None
        raw_score = max(0.0, float(dec.score or 0.0))
        extra_hits = sum(1 for a in direct_anchors if a in combined_norm and a not in [normalize_text(x) for x in dec.matched_clues])
        eff_raw = raw_score + extra_hits * 1.5
        cal_score = min(0.98, round(0.35 + min(eff_raw, 12.0) * 0.052, 4))
        verdict = (
            "ACCEPT"
            if cal_score >= threshold_accept
            else ("REVIEW" if cal_score >= threshold_review else "REJECT")
        )
        is_auth = any(h in url.lower() for h in _AUTHORITATIVE_HOST_HINTS)
        if is_auth and verdict == "ACCEPT":
            epistemic = "SỰ THẬT"
        elif cal_score >= 0.80:
            epistemic = "SỰ THẬT"
        elif verdict in ("ACCEPT", "REVIEW"):
            epistemic = "SUY LUẬN"
        else:
            epistemic = "CẦN XÁC MINH"

        scored.append(
            {
                "index": idx,
                "id": cid,
                "title": title[:140],
                "url": url,
                "snippet": snippet[:240],
                "score": cal_score,
                "confidence": cal_score,
                "verdict": verdict,
                "epistemic_hint": epistemic,
                "matched_clues": list(dec.matched_clues)[:8],
                "reason": "layer2_gatekeeper_match",
            }
        )

    return _partition_and_sort(
        scored,
        engine_used="local_layer2_gatekeeper",
        fallback_reason=fallback_reason,
    )


async def score_candidates_gatekeeper(
    target_profile: str,
    candidates: list[dict[str, Any]],
    *,
    exclude_hints: Optional[list[str]] = None,
    db_path: Optional[Any] = None,
    threshold_accept: float = 0.65,
    threshold_review: float = 0.35,
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """Batch-score up to 40 OSINT search candidates against `target_profile`.

    Uses Google Decisions API (`gemini-decision-1`, 0 output tokens) when a Gemini key is active,
    with automatic fallback to Dupin's offline Layer 2 deterministic Gatekeeper.
    """
    clean_cands = [c for c in (candidates or [])[:40] if isinstance(c, dict)]
    if not clean_cands:
        return {
            "ok": True,
            "engine_used": "none",
            "counts": {"total": 0, "accepted": 0, "review": 0, "rejected": 0},
            "accepted": [],
            "review": [],
            "rejected": [],
            "scored": [],
        }

    clean_excludes = [str(x).strip() for x in (exclude_hints or []) if str(x or "").strip()]
    fallback_reason = ""

    if db_path is not None:
        try:
            store = IntegrationStore(db_path)
            cfg = store.get_local_config()
            if not is_zero_cloud_ai_mode(cfg.active_mode):
                key_row = store.acquire_key("gemini")
                if key_row and key_row.get("api_key"):
                    input_text = _build_decisions_input(target_profile, clean_excludes, clean_cands)
                    questions: dict[str, Any] = {}
                    for i in range(len(clean_cands)):
                        questions[f"c{i}_match"] = {
                            "type": "noul",
                            "instructions": (
                                f"Does candidate [{i}] refer to the exact target entity in TARGET PROFILE "
                                "(and NOT a homonym, unrelated entity, or excluded hint)?"
                            ),
                        }
                        questions[f"c{i}_tier"] = {
                            "type": "choice",
                            "instructions": f"Classify evidence reliability of candidate [{i}] for TARGET PROFILE.",
                            "criteria": {
                                "fact": "Official record, government/university/enterprise registry, decree, or primary biographical profile directly matching target.",
                                "inference": "Plausible indirect connection, secondary news mention, or partial anchor overlap needing cross-verification.",
                                "noise": "Unrelated, homonym collision, excluded entity, spam, or missing target identity.",
                            },
                        }
                    payload = {
                        "model": "gemini-decision-1",
                        "input": input_text,
                        "questions": questions,
                    }
                    headers = {
                        "x-goog-api-key": str(key_row["api_key"]),
                        "Content-Type": "application/json",
                    }
                    if client is not None:
                        resp = await client.post(DECISIONS_API_URL, headers=headers, json=payload, timeout=25.0)
                    else:
                        async with httpx.AsyncClient(timeout=25.0) as temp_client:
                            resp = await temp_client.post(DECISIONS_API_URL, headers=headers, json=payload)

                    if resp.status_code == 200:
                        data = resp.json()
                        answers = data.get("answers")
                        if isinstance(answers, dict) and answers:
                            scored: list[dict[str, Any]] = []
                            for idx, cand in enumerate(clean_cands):
                                ans_m = answers.get(f"c{idx}_match") or {}
                                ans_t = answers.get(f"c{idx}_tier") or {}
                                p_match = round(max(0.0, min(1.0, float(ans_m.get("noul", 0.5)))), 4)
                                conf = round(max(0.0, min(1.0, float(ans_m.get("confidence", 0.5)))), 4)
                                tier = str(ans_t.get("choice") or "").strip().lower()

                                if tier == "noise" or p_match < threshold_review:
                                    verdict = "REJECT"
                                elif p_match >= threshold_accept:
                                    verdict = "ACCEPT"
                                else:
                                    verdict = "REVIEW"

                                if tier == "fact":
                                    epistemic = "SỰ THẬT"
                                elif tier == "inference":
                                    epistemic = "SUY LUẬN"
                                else:
                                    epistemic = "CẦN XÁC MINH"

                                scored.append(
                                    {
                                        "index": idx,
                                        "id": str(cand.get("id") or f"c{idx}"),
                                        "title": str(cand.get("title") or "")[:140],
                                        "url": str(cand.get("url") or ""),
                                        "snippet": str(cand.get("snippet") or cand.get("text") or "")[:240],
                                        "score": p_match,
                                        "confidence": conf,
                                        "verdict": verdict,
                                        "epistemic_hint": epistemic,
                                        "tier": tier or "unknown",
                                        "reason": f"gemini-decision-1 ({tier or 'scored'}, conf={conf})",
                                    }
                                )
                            return _partition_and_sort(scored, engine_used="gemini-decision-1")
                        fallback_reason = "decisions_empty_answers"
                    else:
                        if resp.status_code in (429, 503):
                            store.report_key_error(key_row["id"], is_rate_limit=True)
                        fallback_reason = f"decisions_http_{resp.status_code}"
        except Exception as exc:
            fallback_reason = f"decisions_exc:{type(exc).__name__}"

    return _score_deterministic(
        target_profile,
        clean_cands,
        clean_excludes,
        threshold_accept,
        threshold_review,
        fallback_reason=fallback_reason,
    )
