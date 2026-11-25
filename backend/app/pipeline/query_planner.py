"""Dupin v3 Phase 4 — Dynamic Selectivity-First Query Planner, Disjoint-Context Partitioner & Structured Partial-Name Matcher.

Implements all 4 core principles from DUPIN_MASTER_PLAN.md (Part I):
1. Dynamic IDF-like Selectivity (Tier 0 / Tier 1 list-emitting vs profile-emitting / Tier 2)
   grounded in Self-Information I(k) = -log2 P(k) and Cardinality Minimization |S(Q)|.
2. Disjoint-Context Partitioning: never blindly ANDs separate life stages (e.g. THCS vs THPT vs Univ vs Corp).
3. Structured Partial-Name Matching with AMBIGUOUS_SURNAME_MIDDLE (union of Type A and Type B, {0,3} middle tokens).
4. Information-Deficit detection when input is too ambiguous (single-word name with no Tier 0 anchor).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.normalizer import normalize_text, strip_vietnamese_accents

# Common Vietnamese surnames (normalized, accent-stripped)
VN_SURNAMES: frozenset[str] = frozenset(
    {
        "nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang",
        "bui", "do", "ho", "ngo", "duong", "ly", "truong", "dinh", "doan", "lam",
        "trinh", "mai", "dao", "cao", "ha", "thai", "chau", "luong", "ta", "phung",
        "vuong", "ton", "to", "tang", "la", "quach", "kie", "kieu", "mac", "luc",
        "trieu", "khong", "chung", "giang", "bach", "nghiem", "khuc", "chu", "huy",
    }
)

# Overlap set: Vietnamese tokens that are BOTH common surnames AND very common middle names!
# For these tokens (e.g. "Hoàng Anh" -> could be Hoàng <X> Anh OR <Họ> Hoàng Anh),
# NEVER use exclusive if/else — run UNION of Type A and Type B!
AMBIGUOUS_SURNAME_MIDDLE: frozenset[str] = frozenset(
    {
        "hoang", "mai", "ha", "thai", "lam", "duong", "chau", "cao", "doan",
        "luong", "ngoc", "bao", "gia", "kim", "minh", "thanh", "xuan", "quang",
        "van", "duc", "an", "anh", "linh", "khanh", "tuan", "hai", "son", "phuong",
        "thao", "trung", "vinh", "huy", "khoa", "phuc", "loc", "thien", "giang",
    }
)

# Very common Vietnamese surnames with high population share (lower IDF)
COMMON_SURNAMES_HIGH_FREQ: frozenset[str] = frozenset(
    {"nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang", "bui", "do"}
)

# Giant umbrella organizations whose raw |S| >= 10^4 -> dynamically downgraded to Tier 2 unless sliced!
GIANT_ORG_MARKERS: tuple[str, ...] = (
    "fpt", "viettel", "vnpt", "vingroup", "vng", "mobifone", "agribank", "vietcombank",
    "bidv", "techcombank", "dhqg", "đhqg", "vnu", "đại học quốc gia", "dai hoc quoc gia",
    "bộ giáo dục", "bộ công thương", "google", "microsoft", "amazon", "meta",
)

# Bounded containers with high probability of publishing centralized public rosters (List-emitting)
LIST_EMITTING_MARKERS: tuple[str, ...] = (
    "thpt", "thcs", "tiểu học", "tieu hoc", "trường", "truong", "đh ", "đại học", "dai hoc",
    "học viện", "hoc vien", "cao đẳng", "cao dang", "trung cấp", "trung cap",
    "ueh", "uit", "hcmut", "hcmus", "ussh", "hust", "neu", "ftu", "ptit", "ump", "sgu", "tdtu", "rmit", "hitu",
    "lab", "khoa ", "viện ", "bệnh viện", "hospital", "clinic", "luật sư", "bar association",
    "olympic", "hội thảo", "conference", "giải đấu", "cuộc thi", "clb",
)

# Private commercial orgs that rarely publish centralized employee rosters (Profile-emitting)
PROFILE_EMITTING_MARKERS: tuple[str, ...] = (
    "công ty", "cong ty", "tnhh", "cổ phần", "co phan", "tập đoàn", "tap doan",
    "corp", "inc", "ltd", "llc", "gmbh", "startup", "studio", "agency", "solutions",
    "technologies", "group", "bank", "ventures", "capital",
)


@dataclass
class PartialNameClassification:
    """Structured classification of a target name without exclusive Type A / Type B trap."""

    raw_name: str
    word_count: int
    mode: str  # "full_name" | "type_a_surname_given" | "type_b_middle_given" | "ambiguous_union" | "deficit_single_word"
    first_token: str = ""
    last_token: str = ""
    information_deficit: bool = False
    max_middle_tokens: int = 3


def classify_partial_name(name: str, has_tier0_anchor: bool = False) -> PartialNameClassification:
    """Classify target name grammar cleanly, handling Vietnamese surname/middle-name overlap."""
    clean = re.sub(r"\s+", " ", (name or "").strip())
    parts = [p for p in clean.split() if p]
    wc = len(parts)
    if wc == 0:
        return PartialNameClassification(clean, 0, "deficit_single_word", information_deficit=not has_tier0_anchor)
    if wc == 1:
        return PartialNameClassification(
            clean,
            1,
            "deficit_single_word",
            first_token=parts[0],
            last_token=parts[0],
            information_deficit=not has_tier0_anchor,
        )
    if wc >= 3:
        return PartialNameClassification(
            clean, wc, "full_name", first_token=parts[0], last_token=parts[-1], information_deficit=False
        )

    # Exactly 2 words: check surname & ambiguous overlap!
    first_norm = normalize_text(parts[0])
    in_surname = first_norm in VN_SURNAMES
    in_ambiguous = first_norm in AMBIGUOUS_SURNAME_MIDDLE

    if in_ambiguous:
        mode = "ambiguous_union"
    elif in_surname:
        mode = "type_a_surname_given"
    else:
        mode = "type_b_middle_given"

    return PartialNameClassification(
        raw_name=clean,
        word_count=2,
        mode=mode,
        first_token=parts[0],
        last_token=parts[1],
        information_deficit=False,
        max_middle_tokens=3,
    )


def match_candidate_name_structured(
    candidate_full_name: str,
    target_name: str,
    *,
    has_tier0_anchor: bool = False,
) -> dict[str, Any]:
    """Match a candidate roster name against a (possibly partial) target name.

    Supports:
    - Full name exact/normalized match (rejects extra suffix name token).
    - Type A (`Surname + Given`): `^<Surname> (?:<Middle> ){0,3}<Given>$` (handles 5-word names & compound surnames!).
    - Type B (`Middle + Given`): `^<AnySurname> (?:<Middle> ){0,2}<TargetMiddle> <Given>$`.
    - Ambiguous Union (`AMBIGUOUS_SURNAME_MIDDLE`): accepts BOTH Type A (higher priority score 1.0)
      and Type B (score 0.85, flagged `requires_co_steer=True` when multiple candidates appear).
    """
    cls = classify_partial_name(target_name, has_tier0_anchor=has_tier0_anchor)
    cand_norm = normalize_text(candidate_full_name)
    target_norm = normalize_text(target_name)
    cand_parts = [p for p in cand_norm.split() if p]
    target_parts = [p for p in target_norm.split() if p]

    if not cand_parts or not target_parts:
        return {"matched": False, "match_type": "none", "score": 0.0, "requires_co_steer": False}

    if cls.mode == "deficit_single_word":
        return {"matched": False, "match_type": "deficit", "score": 0.0, "requires_co_steer": True}

    if cls.mode == "full_name":
        if cand_norm == target_norm:
            return {"matched": True, "match_type": "exact_full", "score": 1.0, "requires_co_steer": False}
        # Allow target_parts to match if candidate has same start and end with at most 1 extra middle token
        if (
            len(cand_parts) == len(target_parts) + 1
            and cand_parts[0] == target_parts[0]
            and cand_parts[-1] == target_parts[-1]
            and all(tp in cand_parts for tp in target_parts)
        ):
            return {"matched": True, "match_type": "expanded_middle", "score": 0.85, "requires_co_steer": True}
        return {"matched": False, "match_type": "none", "score": 0.0, "requires_co_steer": False}

    # 2-word structured matching
    t_first, t_last = target_parts[0], target_parts[1]
    is_type_a = (
        len(cand_parts) >= 2
        and len(cand_parts) <= 2 + cls.max_middle_tokens
        and cand_parts[0] == t_first
        and cand_parts[-1] == t_last
    )
    is_type_b = (
        len(cand_parts) >= 3
        and len(cand_parts) <= 3 + cls.max_middle_tokens
        and cand_parts[-2] == t_first
        and cand_parts[-1] == t_last
    )

    if cls.mode == "type_a_surname_given":
        if is_type_a:
            return {"matched": True, "match_type": "type_a_bracket", "score": 0.95, "requires_co_steer": False}
        return {"matched": False, "match_type": "none", "score": 0.0, "requires_co_steer": False}

    if cls.mode == "type_b_middle_given":
        if is_type_b:
            return {"matched": True, "match_type": "type_b_suffix", "score": 0.85, "requires_co_steer": True}
        return {"matched": False, "match_type": "none", "score": 0.0, "requires_co_steer": False}

    # ambiguous_union: check BOTH Type A and Type B!
    if is_type_a:
        return {"matched": True, "match_type": "ambiguous_as_type_a", "score": 0.95, "requires_co_steer": True}
    if is_type_b:
        return {"matched": True, "match_type": "ambiguous_as_type_b", "score": 0.85, "requires_co_steer": True}
    return {"matched": False, "match_type": "none", "score": 0.0, "requires_co_steer": False}


def _classify_org_stage(org: str) -> str:
    """Assign a life-stage bucket so disjoint stages (THCS vs THPT vs University vs Corp) are NEVER blindly ANDed."""
    low = org.lower()
    norm = normalize_text(org)
    if any(k in low or k in norm for k in ("tiểu học", "tieu hoc")):
        return "stage_primary"
    if "thcs" in norm or "trung hoc co so" in norm:
        return "stage_middle"
    if "thpt" in norm or "trung hoc pho thong" in norm or "chuyen" in norm:
        return "stage_high"
    if any(
        k in low or k in norm
        for k in (
            "đại học", "dai hoc", "đh ", "học viện", "hoc vien", "cao đẳng", "cao dang",
            "ueh", "uit", "hcmut", "hcmus", "ussh", "hust", "neu", "ftu", "ptit", "ump", "sgu", "tdtu", "rmit", "hitu",
            "university", "college", "institute",
        )
    ):
        return "stage_university"
    return f"stage_org:{norm[:24]}"


def classify_org_emission(org: str, has_time_slice: bool = False) -> dict[str, Any]:
    """Evaluate an organization along BOTH axes: dynamic cardinality |S| and list-emitting probability P_emit."""
    low = org.lower().strip()
    norm = normalize_text(org)
    is_giant = any(m == norm or m in low for m in GIANT_ORG_MARKERS)
    is_profile_only = any(m in low or m in norm for m in PROFILE_EMITTING_MARKERS)
    is_list_emit = any(m in low or m in norm for m in LIST_EMITTING_MARKERS) and not is_profile_only

    if is_giant and not has_time_slice:
        tier = 2
        est_card = 50_000
    elif is_list_emit:
        tier = 1
        est_card = 600 if has_time_slice else 2_500
    elif is_profile_only:
        tier = 1
        est_card = 500
    else:
        tier = 1
        est_card = 1_500

    p_emit = 0.85 if is_list_emit else (0.15 if is_profile_only else 0.45)
    self_info = round(-math.log2(max(est_card / 100_000_000.0, 1e-9)), 2)
    return {
        "org": org,
        "tier": tier,
        "emission_type": "list_emitting" if is_list_emit else ("profile_emitting" if is_profile_only else "mixed"),
        "p_emit": p_emit,
        "est_cardinality": est_card,
        "self_information_bits": self_info,
        "stage": _classify_org_stage(org),
    }


def estimate_name_selectivity(name: str) -> dict[str, Any]:
    """Dynamic IDF-like selectivity for a person name (rare 4-word names can outrank Tier 1 orgs)."""
    clean = re.sub(r"\s+", " ", (name or "").strip())
    parts = [normalize_text(p) for p in clean.split() if p]
    wc = len(parts)
    if wc <= 1:
        est_card, tier = 500_000, 2
    elif wc == 2:
        est_card, tier = 80_000, 2
    elif wc == 3:
        is_common_surname = parts[0] in COMMON_SURNAMES_HIGH_FREQ
        est_card = 4_000 if is_common_surname else 400
        tier = 2 if is_common_surname else 1
    else:
        # 4+ word full name -> very high selectivity!
        is_common_surname = parts[0] in COMMON_SURNAMES_HIGH_FREQ
        est_card = 120 if is_common_surname else 20
        tier = 1 if is_common_surname else 0

    self_info = round(-math.log2(max(est_card / 100_000_000.0, 1e-9)), 2)
    return {
        "name": clean,
        "tier": tier,
        "est_cardinality": est_card,
        "self_information_bits": self_info,
    }


@dataclass
class QueryPlan:
    """Selectivity-ordered, disjoint-context query execution plan."""

    name_classification: PartialNameClassification
    name_selectivity: dict[str, Any]
    tier0_anchors: list[dict[str, str]] = field(default_factory=list)
    context_groups: list[dict[str, Any]] = field(default_factory=list)
    ordered_queries: list[dict[str, str]] = field(default_factory=list)
    recommended_playbook: str = "general_web"
    information_deficit: bool = False


def build_selectivity_query_plan(
    parsed: dict[str, Any],
    anchors: Optional[dict[str, Any]] = None,
    phone_candidates: Optional[list[str]] = None,
) -> QueryPlan:
    """Build a Selectivity-First, Disjoint-Context query plan following Part I of DUPIN_MASTER_PLAN.md."""
    anchors = anchors or {}
    name = str(parsed.get("target_name") or "").strip()
    dob = str(parsed.get("birth_date") or "").strip()
    byear = parsed.get("birth_year")
    orgs = [str(o).strip() for o in (parsed.get("organizations") or []) if str(o).strip()]
    locs = [str(loc).strip() for loc in (parsed.get("locations") or []) if str(loc).strip()]
    aliases = [str(a).strip() for a in (parsed.get("aliases") or []) if str(a).strip()]
    negs = [str(n).strip() for n in (parsed.get("negative_keywords") or []) if str(n).strip()]
    neg_str = " ".join(f'-"{n}"' if " " in n else f"-{n}" for n in negs[:3])

    # 1. Collect Tier 0 unique identifiers (|S| ≈ 1)
    tier0: list[dict[str, str]] = []
    for s in anchors.get("student_ids", []):
        sid = str(s.get("student_id") or "").strip()
        if sid:
            tier0.append({"kind": "student_id", "value": sid})
    for em in anchors.get("emails", []):
        ev = str(em.get("email") or "").strip()
        if ev:
            tier0.append({"kind": "email", "value": ev})
    for ph in (phone_candidates or parsed.get("phone_candidates") or []):
        digits = re.sub(r"\D+", "", str(ph or ""))
        if len(digits) >= 9:
            tier0.append({"kind": "phone", "value": digits})
    for al in aliases[:2]:
        tier0.append({"kind": "alias", "value": al})

    name_cls = classify_partial_name(name, has_tier0_anchor=bool(tier0))
    name_sel = estimate_name_selectivity(name)

    # 2. Partition organizations into Disjoint Context Groups (by life-stage) with 2-axis emission classification
    has_time = bool(dob or byear)
    stage_groups: dict[str, list[dict[str, Any]]] = {}
    for org in orgs:
        info = classify_org_emission(org, has_time_slice=has_time)
        stage_groups.setdefault(info["stage"], []).append(info)

    context_groups: list[dict[str, Any]] = []
    for stage, items in stage_groups.items():
        best = sorted(items, key=lambda x: (-x["p_emit"], x["est_cardinality"]))[0]
        context_groups.append(
            {
                "stage": stage,
                "primary_org": best["org"],
                "all_orgs_in_stage": [it["org"] for it in items],
                "emission_type": best["emission_type"],
                "p_emit": best["p_emit"],
                "est_cardinality": best["est_cardinality"],
                "tier": best["tier"],
            }
        )
    # Sort context groups: highest list-emitting & smallest cardinality first!
    context_groups.sort(key=lambda g: (g["tier"], -g["p_emit"], g["est_cardinality"]))

    # 3. Choose recommended Playbook dynamically
    if name_cls.information_deficit:
        playbook = "information_deficit_ask_user"
    elif tier0 and any(t["kind"] in ("alias", "email") for t in tier0) and not context_groups:
        playbook = "digital_footprint_pivot"
    elif context_groups and context_groups[0]["emission_type"] == "list_emitting" and name_cls.word_count <= 2:
        playbook = "container_first_roster"
    elif context_groups and context_groups[0]["emission_type"] == "profile_emitting":
        playbook = "profile_cross_recon"
    else:
        playbook = "hybrid_selectivity_search"

    # 4. Emit Selectivity-Ordered Queries (NEVER blindly ANDing disjoint stages!)
    queries: list[dict[str, str]] = []
    seen_q: set[str] = set()

    def _add_q(strategy: str, q_str: str) -> None:
        clean_q = re.sub(r"\s+", " ", q_str).strip()
        if clean_q and clean_q not in seen_q:
            seen_q.add(clean_q)
            queries.append({"strategy": strategy, "query": clean_q})

    # Tier 0 direct queries first
    for t0 in tier0[:3]:
        if t0["kind"] in ("student_id", "phone", "email"):
            if name and name_cls.word_count >= 2:
                _add_q(f"tier0_{t0['kind']}_name", f'"{name}" {t0["value"]} {neg_str}')
            _add_q(f"tier0_{t0['kind']}_exact", f'"{t0["value"]}" {neg_str}')

    # Exact full DOB + Name (both quoted and natural unquoted for split-column HTML tables)
    if dob and name and not name_cls.information_deficit:
        _add_q("tier0_natural_name_dob", f"{name} {dob} {neg_str}")
        _add_q("tier0_exact_name_dob", f'"{name}" {dob} {neg_str}')

    # Disjoint Context Groups: query EACH life-stage independently!
    for grp in context_groups[:4]:
        org = grp["primary_org"]
        org_clause = org if (" " not in org and len(org) <= 10) else f'"{org}"'
        if grp["emission_type"] == "list_emitting" and name_cls.word_count <= 2:
            # Container-First query for partial names on list-emitting portals
            yr_hint = f"{int(byear) + 17}-{int(byear) + 18}" if (byear and grp["stage"] == "stage_high") else (str(byear) if byear else "")
            _add_q(f"container_first:{grp['stage']}", f'{org_clause} danh sách {yr_hint} {neg_str}')
            if name:
                _add_q(f"disjoint_stage_nat:{grp['stage']}", f"{name} {org} {dob or byear or ''} {neg_str}")
        else:
            if name and not name_cls.information_deficit:
                _add_q(f"disjoint_stage:{grp['stage']}", f'"{name}" {org_clause} {neg_str}')
                _add_q(f"disjoint_stage_nat:{grp['stage']}", f"{name} {org} {neg_str}")

    # Dynamic rare-name direct query when no org or high-IDF name
    if name and not name_cls.information_deficit:
        no_acc = strip_vietnamese_accents(name)
        if name_sel["tier"] <= 1 or not context_groups:
            _add_q("dynamic_name_direct", f'"{name}" {byear or ""} {locs[0] if locs else ""} {neg_str}')
        if no_acc.lower() != name.lower() and context_groups:
            _add_q("unaccented_primary_stage", f'"{no_acc}" "{context_groups[0]["primary_org"]}" {neg_str}')

    return QueryPlan(
        name_classification=name_cls,
        name_selectivity=name_sel,
        tier0_anchors=tier0,
        context_groups=context_groups,
        ordered_queries=queries,
        recommended_playbook=playbook,
        information_deficit=name_cls.information_deficit,
    )
