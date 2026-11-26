"""Regression tests for Model Harness v2.1 fixes discovered during live MCP dogfooding."""

from __future__ import annotations

from app.connectors.web_search import (
    _is_malformed_result,
    _sanitize_query_for_serper_free,
    infer_serper_location,
    unwrap_search_url,
)
from app.pipeline.layer2_gatekeeper import _evaluate_relevance_detailed


def test_serper_free_sanitization_collapses_or_chains_instead_of_implicit_and() -> None:
    q = '"Giang Trí Hải" PTIT OR D25 OR N25DCCN OR github'
    sanitized = _sanitize_query_for_serper_free(q)
    assert sanitized == '"Giang Trí Hải" PTIT'

    q_paren = '("Đàm Thanh Hòa" OR "Dam Thanh Hoa") (PTIT OR N25DCCN201)'
    sanitized_p = _sanitize_query_for_serper_free(q_paren)
    assert '"Đàm Thanh Hòa"' in sanitized_p
    assert "PTIT" in sanitized_p
    assert "N25DCCN201" not in sanitized_p
    assert "Dam Thanh Hoa" not in sanitized_p


def test_unwrap_google_goto_and_reject_unwrapped_redirect() -> None:
    raw = "https://www.google.com/goto?url=https%3A%2F%2Fexample.edu.vn%2Froster.pdf"
    assert unwrap_search_url(raw) == "https://example.edu.vn/roster.pdf"

    raw_q = "https://www.google.com/url?q=https%3A%2F%2Fgithub.com%2FQuafdaPoet&sa=U"
    assert unwrap_search_url(raw_q) == "https://github.com/QuafdaPoet"

    assert _is_malformed_result({"url": "https://www.google.com/goto?foo=bar", "title": "Redirect"}) is True
    assert _is_malformed_result({"url": "https://example.edu.vn/roster.pdf", "title": "Roster"}) is False


def test_infer_serper_location_does_not_misclassify_dam_thanh_hoa_as_thanh_hoa_province() -> None:
    assert infer_serper_location('"Dam Thanh Hoa" 2007') == "Vietnam"
    assert infer_serper_location('"Đàm Thanh Hòa" PTITHCM') == "Ho Chi Minh City, Vietnam"
    assert infer_serper_location('"Nguyễn Văn A" Thanh Hóa') == "Thanh Hoa, Vietnam"


def test_gatekeeper_truncated_pdf_dob_column_recognized() -> None:
    parsed = {
        "target_name": "Đàm Thanh Hòa",
        "birth_date": "28/04/2007",
        "birth_year": 2007,
        "organizations": ["TH Kỳ Đồng"],
        "locations": [],
        "keywords": [],
        "aliases": [],
        "negative_keywords": [],
    }
    snippet = "2121 7902579980 Đàm Thanh Hòa Nam 28/04/200Kinh 5/8 TH Kỳ Đồng"
    decision = _evaluate_relevance_detailed(snippet, "https://pdfcoffee.com/quan3.html", parsed)
    assert decision.accepted is True
    assert "28/04/2007" in decision.matched_clues
    assert decision.score >= 7


def test_gatekeeper_diacritic_toponym_veto_thanh_hoa_vs_thanh_hoa() -> None:
    parsed = {
        "target_name": "Đàm Thanh Hòa",
        "birth_year": 2007,
        "organizations": ["TH Kỳ Đồng"],
        "locations": [],
        "keywords": [],
        "aliases": [],
        "negative_keywords": [],
    }
    snippet = "Danh sách dự án xây dựng tại Đầm Thanh Hóa, tỉnh Thanh Hóa năm 2025"
    decision = _evaluate_relevance_detailed(snippet, "https://example.vn/thanh-hoa", parsed)
    assert decision.accepted is False
    assert decision.reject_reason == "diacritic_toponym_veto"
