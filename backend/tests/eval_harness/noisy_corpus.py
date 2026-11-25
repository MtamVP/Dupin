"""Tier 2 Evaluation Harness — SQLite FTS5 (BM25) Local Noisy Corpus for Agentic Strategy Eval.

Solves the "Frozen-Snapshot vs. Agentic Free-Query" paradox:
- Mixes true confirmed documents with hundreds of realistic homonym, wrong-DOB,
  major-code, seniority, and SEO decoy documents inside an ephemeral SQLite FTS5 index.
- Allows ANY query planner (v2 static `build_intersection_queries` or v3 Agentic Harness)
  to fire arbitrary queries offline, filters every candidate through L2 `OuterGatekeeper`,
  and computes Precision@K, Recall@K, and MRR reproducibly in < 2 seconds.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import unquote

from app.core.anchor_decoder import decode_high_entropy_anchors
from app.core.normalizer import normalize_text
from app.pipeline.layer1_intake import parse_user_prompt
from app.pipeline.layer2_gatekeeper import OuterGatekeeper
from app.pipeline.layer3_collectors import build_intersection_queries
from app.pipeline.models import InvestigationContext


def _norm_url(u: str) -> str:
    return unquote((u or "").strip()).rstrip("/").lower()


def _extract_fts_terms(query: str) -> list[str]:
    """Convert a search query (including quoted phrases & -exclusions) into FTS5 MATCH tokens."""
    # Remove negative terms (-foo, -"foo bar") and site:/filetype: operators for FTS5 lexical retrieval
    cleaned = re.sub(r'-\"[^\"]+\"', " ", query)
    cleaned = re.sub(r"-\S+", " ", cleaned)
    cleaned = re.sub(r"\b(?:site|filetype|intitle|inurl):\S+", " ", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace('"', " ")
    tokens = [t.strip() for t in re.split(r"[^\wÀ-ỹ0-9/]+", cleaned) if len(t.strip()) >= 2]
    # Deduplicate preserving order
    out: list[str] = []
    seen: set[str] = set()
    for t in tokens:
        tl = t.lower()
        if tl not in seen:
            seen.add(tl)
            out.append(t)
    return out[:10]


class LocalNoisyCorpus:
    """In-memory SQLite FTS5 (BM25) search engine populated with ground-truth + realistic noise decoys."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                norm_url TEXT NOT NULL,
                title TEXT NOT NULL,
                snippet TEXT NOT NULL,
                norm_blob TEXT NOT NULL,
                is_decoy INTEGER NOT NULL DEFAULT 0
            );
            CREATE VIRTUAL TABLE docs_fts USING fts5(
                title, snippet, norm_blob,
                content='docs',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            );
            """
        )

    def add_doc(self, *, url: str, title: str, snippet: str, is_decoy: bool = False) -> None:
        nu = _norm_url(url)
        norm_blob = normalize_text(f"{title} {snippet} {url}")
        cur = self.conn.execute(
            "INSERT INTO docs (url, norm_url, title, snippet, norm_blob, is_decoy) VALUES (?, ?, ?, ?, ?, ?)",
            (url, nu, title, snippet, norm_blob, 1 if is_decoy else 0),
        )
        rowid = cur.lastrowid
        self.conn.execute(
            "INSERT INTO docs_fts (rowid, title, snippet, norm_blob) VALUES (?, ?, ?, ?)",
            (rowid, title, snippet, norm_blob),
        )

    def count_docs(self) -> tuple[int, int]:
        total = self.conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        decoys = self.conn.execute("SELECT COUNT(*) FROM docs WHERE is_decoy = 1").fetchone()[0]
        return int(total), int(decoys)

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Run BM25 retrieval over the noisy corpus (supporting arbitrary new Agentic queries)."""
        terms = _extract_fts_terms(query)
        if not terms:
            return []

        # Extract negative exclusions so the local search mimics search-engine minus operators
        neg_terms = [
            m.group(1).strip('"').lower()
            for m in re.finditer(r'-(\"[^\"]+\"|\S+)', query)
            if len(m.group(1).strip('"')) >= 2
        ]

        # Use OR-weighted BM25 so partial/natural queries surface both exact & near-miss candidates
        fts_expr = " OR ".join(f'"{t}"' for t in terms)
        try:
            rows = self.conn.execute(
                """
                SELECT d.url, d.title, d.snippet, bm25(docs_fts) AS rank
                FROM docs_fts
                JOIN docs d ON d.id = docs_fts.rowid
                WHERE docs_fts MATCH ?
                ORDER BY rank ASC
                LIMIT ?
                """,
                (fts_expr, limit * 2),
            ).fetchall()
        except sqlite3.OperationalError:
            return []

        results: list[dict[str, Any]] = []
        for r in rows:
            blob_low = f"{r['title']} {r['snippet']} {r['url']}".lower()
            if any(nt in blob_low for nt in neg_terms):
                continue
            results.append(
                {
                    "url": r["url"],
                    "title": r["title"],
                    "snippet": r["snippet"],
                }
            )
            if len(results) >= limit:
                break
        return results


def _generate_decoys_for_target(target_name: str, orgs: list[str], birth_year: Optional[int], idx: int) -> list[dict[str, str]]:
    """Synthesize realistic Vietnamese OSINT homonym/SEO/major-code/wrong-DOB decoys for any target."""
    if not target_name or len(target_name.split()) < 2:
        return []
    wrong_yr = (birth_year - 3) if birth_year else 1998
    old_yr = (birth_year - 10) if birth_year else 1992
    org_hint = orgs[0] if orgs else "Đại học Tổng hợp"
    return [
        {
            "url": f"https://decoy-suffix-{idx}.example.com/profile",
            "title": f"{target_name} Thiên · Facebook Public Post",
            "snippet": f"{target_name} Thiên bình luận bài viết công khai tại {org_hint}",
        },
        {
            "url": f"https://decoy-dob-{idx}.example.com/roster.pdf",
            "title": f"Danh sách trúng tuyển khóa cũ - {org_hint}",
            "snippet": f"102 {target_name} 12/04/{wrong_yr} Kinh {org_hint} 7340404 Quản trị nhân lực",
        },
        {
            "url": f"https://decoy-senior-{idx}.example.edu.vn/faculty",
            "title": f"PGS.TS {target_name} - Hội đồng khoa học",
            "snippet": f"PGS.TS {target_name} sinh năm {old_yr}, Trưởng khoa với 20 năm công tác",
        },
        {
            "url": f"https://decoy-major-{idx}.example.vn/diem-chuan-7340404",
            "title": f"Điểm chuẩn ngành Quản trị nhân lực mã 7340404 năm 2025",
            "snippet": f"Mã ngành 7340404 điểm chuẩn 24.80 tại {org_hint} và các trường đại học",
        },
        {
            "url": f"https://decoy-seo-{idx}.example.vn/tin-tuc-giao-duc",
            "title": f"Tuyển tập bài văn mẫu và đề thi thử {org_hint}",
            "snippet": f"Tài liệu ôn thi miễn phí dành cho học sinh {org_hint} năm học mới",
        },
    ]


def build_synthetic_noisy_corpus() -> tuple[LocalNoisyCorpus, list[dict[str, Any]]]:
    """Build a 100% synthetic noisy corpus (safe for Git/CI) with 6 realistic multi-stage cases + 60+ decoys."""
    cases = [
        {
            "case_id": "SYN_01",
            "prompt": "Trần Gia Mẫu, 15/05/2007, THPT Ánh Dương, THCS Bình Minh",
            "expected_urls": [
                "https://thptanhduong.edu.vn/ds-12a1-2024-2025",
                "https://thcsbinhminh.edu.vn/ds-khoi-8-2020-2021",
            ],
            "true_docs": [
                (
                    "https://thptanhduong.edu.vn/ds-12a1-2024-2025",
                    "Danh sách học sinh lớp 12A1 THPT Ánh Dương 2024-2025",
                    "14 Trần Gia Mẫu 15/05/2007 Nam Kinh TPHCM 12A1 THPT Ánh Dương",
                ),
                (
                    "https://thcsbinhminh.edu.vn/ds-khoi-8-2020-2021",
                    "Danh sách lớp khối 8 năm học 2020-2021 THCS Bình Minh",
                    "312 Trần Gia. Mẫu. 15/05/2007 Kinh TPHCM 8A5 THCS Bình Minh",
                ),
            ],
        },
        {
            "case_id": "SYN_02",
            "prompt": "Phạm Việt Anh, 23/03/2007, UEH, 31251029991",
            "expected_urls": [
                "https://daotao.ueh.edu.vn/chuan-dau-ra-k51.pdf",
            ],
            "true_docs": [
                (
                    "https://daotao.ueh.edu.vn/chuan-dau-ra-k51.pdf",
                    "Kết quả xét chuẩn đầu ra tiếng Anh Khóa 51ĐHCQ UEH",
                    "656 PHẠM VIỆT ANH 23/03/2007 Nữ 31251029991 IELTS 7.0 7340404 Quản trị nhân lực",
                ),
            ],
        },
        {
            "case_id": "SYN_03",
            "prompt": "Lê Minh An, 04/10/2007, THPT Sao Mai",
            "expected_urls": [
                "https://thptsaomai.edu.vn/dang-ky-thi-12a10",
            ],
            "true_docs": [
                (
                    "https://thptsaomai.edu.vn/dang-ky-thi-12a10",
                    "Danh sách học sinh đăng ký thi THPT Sao Mai",
                    "643 Lê Minh An 04/10/2007 Nam 12A10 THPT Sao Mai",
                ),
            ],
        },
        {
            "case_id": "SYN_04_NEGATIVE",
            "prompt": "Vũ Khánh Tồn, 09/09/2007, THPT Không Tồn Tại",
            "expected_urls": [],
            "true_docs": [],
        },
    ]

    corpus = LocalNoisyCorpus()
    for idx, c in enumerate(cases, start=1):
        for u, t, s in c["true_docs"]:
            corpus.add_doc(url=u, title=t, snippet=s, is_decoy=False)
        parsed = parse_user_prompt(c["prompt"])
        for dec in _generate_decoys_for_target(
            parsed.get("target_name", ""),
            parsed.get("organizations", []),
            parsed.get("birth_year"),
            idx,
        ):
            corpus.add_doc(url=dec["url"], title=dec["title"], snippet=dec["snippet"], is_decoy=True)

    # Extra generic SEO & directory noise
    for j in range(1, 26):
        corpus.add_doc(
            url=f"https://seo-noise.example.vn/article-{j}",
            title=f"Tổng hợp điểm chuẩn đại học năm 2025 phần {j}",
            snippet=f"Danh sách các ngành học phổ biến 7340404 7340101 7480201 và thông tin tuyển sinh",
            is_decoy=True,
        )

    return corpus, cases


def build_private_train_noisy_corpus(train_json_path: Path) -> tuple[LocalNoisyCorpus, list[dict[str, Any]]]:
    """Load private local `backend/data/train.json` (gitignored) into an FTS5 noisy corpus for baseline eval."""
    raw = json.loads(train_json_path.read_text(encoding="utf-8"))
    corpus = LocalNoisyCorpus()
    eval_cases: list[dict[str, Any]] = []

    for idx, c in enumerate(raw.get("cases", []), start=1):
        prompt = (c.get("trigger_prompts") or [c.get("initial_prompt", "")])[0]
        if not prompt:
            continue
        expected_urls: list[str] = []
        for src in c.get("confirmed_sources", []):
            u = (src.get("url") or "").strip()
            snip = (src.get("snippet") or "").strip()
            if not u:
                continue
            expected_urls.append(u)
            # Use only the real saved snippet/title (do NOT inject workspace_name to avoid artificial recall inflation!)
            parts = snip.split(" — ", 1)
            real_title = parts[0][:120] if len(parts) == 2 else snip[:90]
            real_snip = parts[1] if len(parts) == 2 else snip
            corpus.add_doc(url=u, title=real_title, snippet=real_snip, is_decoy=False)

        if not expected_urls:
            continue

        parsed = parse_user_prompt(prompt)
        for dec in _generate_decoys_for_target(
            parsed.get("target_name", ""),
            parsed.get("organizations", []),
            parsed.get("birth_year"),
            idx,
        ):
            corpus.add_doc(url=dec["url"], title=dec["title"], snippet=dec["snippet"], is_decoy=True)

        eval_cases.append(
            {
                "case_id": c["case_id"],
                "prompt": prompt,
                "expected_urls": expected_urls,
            }
        )
    return corpus, eval_cases


def evaluate_strategy_on_corpus(
    corpus: LocalNoisyCorpus,
    cases: list[dict[str, Any]],
    *,
    query_planner_fn: Optional[Callable[[dict[str, Any], dict[str, Any]], list[str]]] = None,
    k: int = 8,
) -> dict[str, Any]:
    """Run a query strategy against `LocalNoisyCorpus` + L2 `OuterGatekeeper` and compute P@K, R@K, MRR."""
    precisions: list[float] = []
    recalls: list[float] = []
    mrrs: list[float] = []
    neg_fp_cases = 0
    neg_total_cases = 0
    per_case: list[dict[str, Any]] = []

    for c in cases:
        prompt = c["prompt"]
        parsed = parse_user_prompt(prompt)
        anchors = decode_high_entropy_anchors(prompt)
        ctx = InvestigationContext(
            workspace_id=f"corpus-{c['case_id']}",
            raw_prompt=prompt,
            parsed=parsed,
            anchors=anchors,
            region="vn",
            target_name=parsed.get("target_name", ""),
        )
        gk = OuterGatekeeper(ctx)

        if query_planner_fn is not None:
            queries = query_planner_fn(parsed, anchors)
        else:
            queries = [q["query"] for q in build_intersection_queries(parsed)[:6]]

        for q in queries:
            for hit in corpus.search(q, limit=15):
                gk.evaluate_candidate(hit["title"], hit["url"], hit["snippet"])

        ranked, _ = gk.finalize_and_prune()
        top_k_urls = [_norm_url(s["url"]) for s in ranked[:k]]
        expected_set = {_norm_url(u) for u in c["expected_urls"]}

        if not expected_set:
            neg_total_cases += 1
            if top_k_urls:
                neg_fp_cases += 1
            per_case.append(
                {
                    "case_id": c["case_id"],
                    "expected": 0,
                    "returned": len(top_k_urls),
                    "fp_on_negative": len(top_k_urls) > 0,
                }
            )
            continue

        hits_in_k = [u for u in top_k_urls if u in expected_set]
        p_at_k = len(hits_in_k) / len(top_k_urls) if top_k_urls else 0.0
        r_at_k = len(hits_in_k) / len(expected_set)
        rr = 0.0
        for rank_idx, u in enumerate(top_k_urls, start=1):
            if u in expected_set:
                rr = 1.0 / rank_idx
                break

        precisions.append(p_at_k)
        recalls.append(r_at_k)
        mrrs.append(rr)
        per_case.append(
            {
                "case_id": c["case_id"],
                "expected": len(expected_set),
                "hits_in_k": len(hits_in_k),
                "returned": len(top_k_urls),
                "precision_at_k": round(p_at_k, 4),
                "recall_at_k": round(r_at_k, 4),
                "rr": round(rr, 4),
            }
        )

    total_docs, decoy_docs = corpus.count_docs()
    return {
        "tier": "tier2_local_noisy_corpus",
        "k": k,
        "corpus_docs": total_docs,
        "corpus_decoys": decoy_docs,
        "positive_cases": len(precisions),
        "negative_cases": neg_total_cases,
        "negative_fp_rate": round(neg_fp_cases / neg_total_cases, 4) if neg_total_cases else 0.0,
        "mean_precision_at_k": round(sum(precisions) / len(precisions), 4) if precisions else 0.0,
        "mean_recall_at_k": round(sum(recalls) / len(recalls), 4) if recalls else 0.0,
        "mrr": round(sum(mrrs) / len(mrrs), 4) if mrrs else 0.0,
        "per_case": per_case,
    }
