"""Unit tests for Multimodal Layer-1 Intake: EXIF/GPS, Visual OSINT (IMINT), vCard/CSV/XLSX File Extraction,
and Attachment-Only Investigation Hydration.
"""

from __future__ import annotations

import base64
import io
import struct
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.connectors.multimodal_intake import (
    build_imint_vision_prompt,
    extract_image_exif_metadata,
    extract_uploaded_file_text,
)
from app.core.graph_store import GraphStore
from app.main import app
from app.pipeline.layer1_intake import run_layer1_intake


def _build_synthetic_jpeg_with_exif() -> str:
    """Construct a minimal valid JPEG APP1 EXIF binary with Make, Model, and GPS coordinates."""
    # Little-endian TIFF ('II', 42, offset 8)
    # Root IFD at offset 8 with 3 entries: Make (0x010F), Model (0x0110), GPS IFD Pointer (0x8825)
    make_bytes = b"Canon\x00"
    model_bytes = b"EOS R5\x00\x00"
    # Root IFD: 2 + 3*12 + 4 = 42 bytes -> ends at offset 50
    # Make string at offset 50 (len 6), Model string at offset 56 (len 8), GPS IFD at offset 64
    root_ifd = struct.pack("<H", 3)
    root_ifd += struct.pack("<HHII", 0x010F, 2, len(make_bytes), 50)
    root_ifd += struct.pack("<HHII", 0x0110, 2, len(model_bytes), 56)
    root_ifd += struct.pack("<HHII", 0x8825, 4, 1, 64)
    root_ifd += struct.pack("<I", 0)

    # GPS IFD at offset 64 with 4 entries: LatRef ('N'), Lat (3 rationals), LngRef ('E'), Lng (3 rationals)
    # GPS IFD size: 2 + 4*12 + 4 = 54 bytes -> ends at offset 118
    # Lat rationals at 118 (24 bytes: 10 deg, 46 min, 36 sec -> 10.776667)
    # Lng rationals at 142 (24 bytes: 106 deg, 42 min, 0 sec -> 106.7)
    gps_ifd = struct.pack("<H", 4)
    gps_ifd += struct.pack("<HHI4s", 0x0001, 2, 2, b"N\x00\x00\x00")
    gps_ifd += struct.pack("<HHII", 0x0002, 5, 3, 118)
    gps_ifd += struct.pack("<HHI4s", 0x0003, 2, 2, b"E\x00\x00\x00")
    gps_ifd += struct.pack("<HHII", 0x0004, 5, 3, 142)
    gps_ifd += struct.pack("<I", 0)

    lat_rats = struct.pack("<IIIIII", 10, 1, 46, 1, 36, 1)
    lng_rats = struct.pack("<IIIIII", 106, 1, 42, 1, 0, 1)

    tiff = b"II" + struct.pack("<HI", 42, 8) + root_ifd + make_bytes + model_bytes + gps_ifd + lat_rats + lng_rats
    app1_payload = b"Exif\x00\x00" + tiff
    jpeg = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload + b"\xff\xd9"
    return base64.b64encode(jpeg).decode("ascii")


def test_pure_python_exif_gps_and_imint_prompt() -> None:
    b64 = _build_synthetic_jpeg_with_exif()
    meta = extract_image_exif_metadata(b64)
    assert meta["has_exif"] is True
    assert "Canon" in meta["summary_text"]
    assert "EOS R5" in meta["summary_text"]
    assert abs(meta["gps_lat"] - 10.776667) < 0.001
    assert abs(meta["gps_lng"] - 106.7) < 0.001

    v_prompt = build_imint_vision_prompt("")
    assert "Đồng phục" in v_prompt
    assert "GEOINT" in v_prompt
    assert "Họ và tên:" in v_prompt


def test_extract_uploaded_vcard_csv_xlsx_and_api_endpoints() -> None:
    # 1. vCard (.vcf)
    vcf_raw = (
        "BEGIN:VCARD\n"
        "VERSION:3.0\n"
        "FN:Trần Minh Mẫu\n"
        "ORG:Đại học Kinh tế TP.HCM (UEH)\n"
        "TEL;TYPE=CELL:0901234567\n"
        "BDAY:1998\n"
        "ADR:;;Quận 3;TP.HCM;;;\n"
        "END:VCARD\n"
    )
    vcf_b64 = base64.b64encode(vcf_raw.encode("utf-8")).decode("ascii")
    res_vcf = extract_uploaded_file_text(vcf_b64, "contact.vcf")
    assert res_vcf["ok"] is True
    assert "Họ và tên: Trần Minh Mẫu" in res_vcf["extracted_text"]
    assert "Điện thoại: 0901234567" in res_vcf["extracted_text"]

    # 2. Excel (.xlsx)
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "DanhSach"
    ws.append(["Họ và tên", "MSSV", "Trường", "Điện thoại"])
    ws.append(["Trần Minh Mẫu", "31231024455", "UEH", "0901234567"])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    res_xlsx = extract_uploaded_file_text(xlsx_b64, "roster.xlsx")
    assert res_xlsx["ok"] is True
    assert res_xlsx["doc_type"] == "xlsx"
    assert "31231024455" in res_xlsx["extracted_text"]

    # 3. FastAPI Endpoints (/api/tools/extract-file & /api/tools/extract-image-exif)
    client = TestClient(app)
    r1 = client.post("/api/tools/extract-file", json={"filename": "contact.vcf", "content_b64": vcf_b64})
    assert r1.status_code == 200 and r1.json()["ok"] is True

    r2 = client.post(
        "/api/tools/extract-image-exif",
        json={"filename": "photo.jpg", "content_b64": _build_synthetic_jpeg_with_exif()},
    )
    assert r2.status_code == 200 and r2.json()["has_exif"] is True


@pytest.mark.asyncio
async def test_layer1_intake_hydrates_from_attached_file_without_text_prompt() -> None:
    attached_text = (
        "Họ và tên: Trần Minh Mẫu\n"
        "Năm sinh: 1998\n"
        "Đơn vị công tác: UEH\n"
        "Điện thoại: 0901234567\n"
        "Địa điểm: TP.HCM"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        store = GraphStore(db_path=Path(tmpdir) / "mm.db")
        ws = store.create_workspace(SimpleNamespace(name="MM Test", description=""))
        ctx = await run_layer1_intake(
            store=store,
            workspace_id=ws.id,
            prompt="Phân tích dữ liệu đính kèm và truy vết mục tiêu",
            attached_file_text=attached_text,
            image_b64=_build_synthetic_jpeg_with_exif(),
        )
        assert ctx.parsed["target_name"] == "Trần Minh Mẫu"
        assert ctx.parsed["birth_year"] == 1998
        assert "UEH" in ctx.parsed["organizations"]
        assert "0901234567" in ctx.parsed["phone_candidates"]
        assert "10.776667" in ctx.geo_blob


@pytest.mark.asyncio
async def test_layer1_conversational_wrapper_replaced_by_vision_section4_without_browser_tab_noise() -> None:
    """Conversational prompt ('thông tin của Long nè') + Vision OCR with browser tabs must extract Section 4 only."""
    vision_like_text = (
        "1. [OCR Văn bản]\n"
        "Họ và tên: Trần Gia Mẫu\n"
        "Instagram: giamau_dev\n"
        "3. [Bối cảnh & Địa lý]\n"
        "Các tab trình duyệt khác trên thanh Taskbar: Ôn Tập Học Máy, Chương 8 - Google Drive, Dupin.\n"
        "4. [Tóm tắt Trường Chuẩn Hóa]\n"
        "Họ và tên: Trần Gia Mẫu\n"
        "Năm sinh: 2007\n"
        "Đơn vị công tác: RMIT Vietnam / Cựu học sinh THPT Lê Quý Đôn TP. HCM\n"
        "Địa điểm: Thành phố Hồ Chí Minh\n"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        store = GraphStore(db_path=Path(tmpdir) / "mm_conv.db")
        ws = store.create_workspace(SimpleNamespace(name="Conv Test", description=""))
        ctx = await run_layer1_intake(
            store=store,
            workspace_id=ws.id,
            prompt="thông tin của Mẫu nè",
            attached_file_text=vision_like_text,
        )
        assert ctx.parsed["target_name"] == "Trần Gia Mẫu"
        assert all("google drive" not in o.lower() and "chương 8" not in o.lower() for o in ctx.parsed["organizations"])
        assert any("rmit" in o.lower() for o in ctx.parsed["organizations"])


@pytest.mark.asyncio
async def test_layer1_combines_dossier_birth_year_with_vision_partial_day_month() -> None:
    """When Dossier already has 'Năm sinh: 2007' and Vision OCR reads 'Ngày sinh: 31 tháng 7',
    Layer 1 must hydrate birth_year=2007 and synthesize full birth_date='31/07/2007'.
    """
    vision_like_text = (
        "1. [OCR Văn bản]\n"
        "Họ và tên: Trần Gia Mẫu\n"
        "Ngày sinh: 31 tháng 7\n"
        "4. [Tóm tắt Trường Chuẩn Hóa]\n"
        "Họ và tên: Trần Gia Mẫu\n"
        "Năm sinh: 31 tháng 7 (Chưa rõ năm sinh)\n"
        "Đơn vị công tác: RMIT Vietnam\n"
        "Địa điểm: Thành phố Hồ Chí Minh\n"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        store = GraphStore(db_path=Path(tmpdir) / "mm_dob.db")
        ws = store.create_workspace(SimpleNamespace(name="DOB Synthesis Test", description=""))
        store.add_dossier_item(ws.id, "Họ và tên", "Trần Gia Mẫu", "")
        store.add_dossier_item(ws.id, "Năm sinh", "2007", "")

        ctx = await run_layer1_intake(
            store=store,
            workspace_id=ws.id,
            prompt="thông tin của Mẫu nè",
            attached_file_text=vision_like_text,
        )
        assert ctx.parsed["target_name"] == "Trần Gia Mẫu"
        assert ctx.parsed["birth_year"] == 2007
        assert ctx.parsed["birth_date"] == "31/07/2007"
        assert "2007" not in ctx.parsed["keywords"]

        v_prompt = build_imint_vision_prompt("xem ảnh", dossier_context="Họ và tên: Trần Gia Mẫu\nNăm sinh: 2007")
        assert "Năm sinh: 2007" in v_prompt
        assert "31/07/2007" in v_prompt or "DD/MM/YYYY" in v_prompt


@pytest.mark.asyncio
async def test_entity_scoped_dossier_isolation_and_field_key_update() -> None:
    """Primary target and Related Person dossier entries must remain strictly isolated,
    and PATCH /api/dossier/{id} must allow updating BOTH field_key and field_value.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        store = GraphStore(db_path=Path(tmpdir) / "scoped.db")
        ws = store.create_workspace(SimpleNamespace(name="Trần Gia Mẫu", description=""))
        # Primary target dossier
        item_primary_year = store.add_dossier_item(ws.id, "Năm sinh", "2007", category="spatiotemporal")
        store.add_dossier_item(ws.id, "Họ và tên", "Trần Gia Mẫu", category="identity")
        store.add_dossier_item(ws.id, "Trường / Tổ chức", "RMIT Vietnam", category="education_career")
        # Related person dossier (brother)
        store.add_dossier_item(
            ws.id, "Họ và tên", "Trần Anh Khoa", category="social_relation",
            subject_name="Trần Anh Khoa", subject_relation="Anh ruột",
        )
        store.add_dossier_item(
            ws.id, "Năm sinh", "2001", category="spatiotemporal",
            subject_name="Trần Anh Khoa", subject_relation="Anh ruột",
        )
        store.add_dossier_item(
            ws.id, "Trường / Tổ chức", "HCMUT", category="education_career",
            subject_name="Trần Anh Khoa", subject_relation="Anh ruột",
        )

        # Updating BOTH field_key and field_value works
        updated = store.update_dossier_item(item_primary_year["id"], field_key="Ngày sinh", field_value="31/07/2007")
        assert updated is not None
        assert updated["field_key"] == "Ngày sinh"
        assert updated["field_value"] == "31/07/2007"

        # 1. Investigating primary target must hydrate ONLY primary target (2007, RMIT), NEVER brother's 2001/HCMUT
        ctx_primary = await run_layer1_intake(
            store=store,
            workspace_id=ws.id,
            prompt="tìm thêm thông tin về Trần Gia Mẫu",
        )
        assert ctx_primary.parsed["target_name"] == "Trần Gia Mẫu"
        assert ctx_primary.parsed["birth_date"] == "31/07/2007"
        assert ctx_primary.parsed["birth_year"] == 2007
        assert any("rmit" in o.lower() for o in ctx_primary.parsed["organizations"])
        assert all("hcmut" not in o.lower() for o in ctx_primary.parsed["organizations"])

        # Simulate prior assistant turn for primary target, then pivot to brother
        store.add_chat_message(
            ws.id, role="assistant", content="ok", payload={"parsed_clues": {"target_name": "Trần Gia Mẫu"}}
        )
        ctx_brother = await run_layer1_intake(
            store=store,
            workspace_id=ws.id,
            prompt="Trần Anh Khoa là anh ruột của Trần Gia Mẫu",
        )
        assert ctx_brother.parsed["target_name"] == "Trần Anh Khoa"
        assert ctx_brother.parsed["birth_year"] == 2001
        assert ctx_brother.parsed["birth_date"] == ""
        assert any("hcmut" in o.lower() for o in ctx_brother.parsed["organizations"])
        assert all("rmit" not in o.lower() for o in ctx_brother.parsed["organizations"])


def test_cross_row_dob_veto_long_org_split_and_disambiguation_filter() -> None:
    """Verify Gatekeeper rejects cross-row DOB/suffix coincidences, Layer 1 keeps RMIT Vietnam,
    and Co-Steer disambiguation never suggests generic document words like '-DANH'.
    """
    from app.pipeline.layer1_intake import _clean_org_and_extract_major
    from app.pipeline.layer2_gatekeeper import score_source_relevance
    from app.pipeline.layer4_deep_core import build_disambiguation_cards

    # 1. Long org splitting preserves RMIT Vietnam AND parenthetical THPT Lê Quý Đôn
    orgs, _ = _clean_org_and_extract_major(
        "School of Science, Engineering & Technology - RMIT Vietnam (Cựu học sinh Trường THPT Lê Quý Đôn TP.HCM)"
    )
    assert any("rmit" in o.lower() for o in orgs)
    assert any("lê quý đôn" in o.lower() for o in orgs)

    # 2. Cross-row DOB & suffix false positives must be rejected
    parsed = {
        "target_name": "Trần Gia Mẫu",
        "birth_date": "31/07/2007",
        "birth_year": 2007,
        "organizations": ["RMIT Vietnam", "THPT Lê Quý Đôn TP.HCM"],
        "locations": ["TP.HCM"],
        "aliases": [],
        "keywords": [],
        "negative_keywords": [],
    }
    ok_suffix, _, _ = score_source_relevance(
        "24 10A1 Trần Gia Mẫu Nhật 24/10/2007 Đắk Lắk | 100 10A3 Nguyễn Thị Kim Ngân 31/07/2007 Đắk Nông",
        "http://c3phanboichau.daknong.edu.vn/DS-10.pdf",
        parsed,
    )
    assert ok_suffix is False

    ok_diff_dob_same_yr, _, _ = score_source_relevance(
        "TRẦN GIA MẪU Nam 01/03/2007 D20KTDT1 ... 31/07/2007 D20KTDT1",
        "https://www.scribd.com/document/960039499/DS-XE.pdf",
        parsed,
    )
    assert ok_diff_dob_same_yr is False

    ok_shareholder, _, _ = score_source_relevance(
        "31/07/2007 69 Bùi Thị Xuân Q1 ... 3298 TRẦN GIA MẪU 012381465 09/09/2004 Khương Đình",
        "https://www.thanhcong.com.vn/shareholder.pdf",
        parsed,
    )
    assert ok_shareholder is False

    ok_real, score_real, _ = score_source_relevance(
        "DANH SÁCH HỌC SINH LỚP 10A1 THPT Lê Quý Đôn TP.HCM 16 105090 Trần Gia Mẫu 31/07/2007",
        "https://www.thpt-lequydon-hcm.edu.vn/2022-2023/10A1.pdf",
        parsed,
    )
    assert ok_real is True and score_real >= 7

    # Split-column false positive ("Mẫu. 06/11/2007 ... Minh. 31/07/2007") must be rejected!
    ok_split_fp, _, _ = score_source_relevance(
        "Mẫu. 06/11/2007 CCQ2518C. 24 |2125180099 Huỳnh Đức. Minh. 31/07/2007 CCQ2518C",
        "https://ddt.hitu.edu.vn/download.php?id=5046",
        parsed,
    )
    assert ok_split_fp is False

    # Real org article (Name + THPT Lê Quý Đôn) must outrank bare-year Studocu homonym (Name + 2007)!
    ok_org_art, score_org_art, _ = score_source_relevance(
        "Trần Gia Mẫu, lớp 12A3 Trường THPT Lê Quý Đôn, TP.HCM cho biết.",
        "https://tuoitre.vn/du-an-khat-vong-thong-nhat.htm",
        parsed,
    )
    ok_bare_yr, score_bare_yr, _ = score_source_relevance(
        "1334 11230351 TRẦN GIA MẪU AEP1334 ... 2007 LƯƠNG PHƯƠNG THẢO",
        "https://www.studocu.vn/vn/document/neu/aep/145767867",
        parsed,
    )
    assert ok_org_art is True and score_org_art > score_bare_yr

    # 3. Co-Steer disambiguation must suggest distinctive acronym ('AEP'), never generic 'DANH'
    cards = build_disambiguation_cards(
        parsed,
        [
            {
                "title": "DANH SÁCH DỰ THI CHƯƠNG TRÌNH TIÊN TIẾN KHÓA 65 AEP",
                "url": "https://www.studocu.vn/vn/document/neu/aep/145767867",
                "snippet": "1334 11230351 TRẦN GIA MẪU AEP1334",
                "match_score": 2,
            }
        ],
    )
    assert len(cards) == 1
    assert cards[0]["suggested_negative"].upper() != "DANH"
    assert cards[0]["suggested_negative"] == "AEP"


def test_parenthetical_alias_name_split_and_gatekeeper_match() -> None:
    """'Zhang Xin Hai (Oliver Zhang)' must split into target_name='Zhang Xin Hai' and aliases=['Oliver Zhang'],
    never polluting keywords or causing 0/46 Gatekeeper matches!
    """
    from app.pipeline.layer1_intake import parse_user_prompt
    from app.pipeline.layer2_gatekeeper import score_source_relevance

    parsed = parse_user_prompt("Zhang Xin Hai (Oliver Zhang)")
    assert parsed["target_name"] == "Zhang Xin Hai"
    assert "Oliver Zhang" in parsed["aliases"]
    assert "Zhang Xin Hai (Oliver Zhang)" not in parsed["keywords"]

    ok_alt, score_alt, _ = score_source_relevance(
        "Oliver Zhang - Software Engineer at Example Corp",
        "https://www.linkedin.com/in/oliver-zhang",
        parsed,
    )
    assert ok_alt is True and score_alt >= 4
