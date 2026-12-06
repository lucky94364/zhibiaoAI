"""Read-only checklist projection: structure, page labels and scope.
The projection is not a new requirement source; these tests assert it keeps
requirement IDs/refs and never invents pages or technical-review content.
"""
from copy import deepcopy

from app.services.checklist import project_checklist
from test_s02 import env, create, validate


def ref(block, quote, page=15, label="10"):
    return {
        "block_id": block,
        "quote": quote,
        "file_id": "DOC-test",
        "parse_job_id": "JOB-test",
        "page_index": page,
        "printed_page_label": label,
        "source_method": "native_text",
    }


def requirement(requirement_id, title, category, domain, **values):
    return {
        "requirement_id": requirement_id,
        "revision": 1,
        "title": title,
        "category": category,
        "requirement_domain": domain,
        "handling_type": "evidence",
        "proof_forms": [],
        "subject_role": "bidder",
        "expected_material_types": [],
        "conditions": [],
        "logic": None,
        "source_refs": [],
        "phase": "bid",
        "ambiguities": [],
        **values,
    }


def test_projection_keeps_checklist_scope_refs_and_page_labels():
    tax_ref = ref("BLK-tax", "依法缴纳税收和社会保障资金的良好记录", 15, "10")
    format_ref = ref("BLK-format", "投标文件完整性、规范、清晰易辨认", 18, "13")
    tech_ref = ref("BLK-tech", "技术参数响应情况30分", 20, "15")
    base = requirement(
        "REQ-base", "申请人基本资格要求", "eligibility", "supplier",
        conditions=[
            {"condition_key": "tax", "description": "依法缴纳税收和社会保障资金", "source_refs": [tax_ref]},
            {"condition_key": "social", "description": "依法缴纳社会保障资金", "source_refs": [tax_ref]},
        ],
        source_refs=[tax_ref],
    )
    performance = requirement(
        "REQ-performance", "近三年同类信息化设备供货业绩", "scoring", "commercial",
        proof_forms=["合同复印件", "验收报告"],
        conditions=[{"condition_key": "score", "description": "每个2分，最高得6分", "source_refs": [format_ref]}],
        source_refs=[format_ref],
    )
    technical = requirement("REQ-tech", "技术参数响应情况评分", "scoring", "commercial", source_refs=[tech_ref])
    municipal = requirement(
        "REQ-municipal", "投标人须具有市政工程承包三级资质", "eligibility", "supplier",
        source_refs=[tax_ref],
    )

    result = project_checklist("PRJ-test", [base, performance, technical, municipal])
    assert result["status"] == "projected"
    assert len(result["items"]) == 18
    assert [group["stage"] for group in result["groups"]] == ["qualification", "commercial"]
    assert [len(group["items"]) for group in result["groups"]] == [13, 5]

    tax_item = next(item for item in result["items"] if item["item_key"] == "q04")
    social_item = next(item for item in result["items"] if item["item_key"] == "q05")
    assert tax_item["requirement_ids"] == ["REQ-base"]
    assert social_item["requirement_ids"] == ["REQ-base"]
    assert tax_item["source_refs"][0]["page_index"] == 15
    assert tax_item["source_refs"][0]["printed_page_label"] == "10"
    assert tax_item["evidence_required"] == ["完税凭证/纳税证明（依法免税的提供证明）"]
    assert social_item["evidence_required"] == ["社保缴纳凭证/社保缴纳明细（依法免缴的提供证明）"]

    municipal_item = next(item for item in result["items"] if item["item_key"] == "q10")
    assert municipal_item["requirement_ids"] == ["REQ-municipal"]
    assert municipal_item["source_refs"][0]["printed_page_label"] == "10"
    assert all(
        item["status"] == "missing"
        for item in result["items"]
        if item["item_key"] in {"q11", "q12", "q13"}
    )

    performance_item = next(item for item in result["items"] if item["item_key"] == "c02")
    assert performance_item["requirement_ids"] == ["REQ-performance"]
    assert performance_item["evidence_required"] == ["合同复印件", "验收报告"]
    assert performance_item["score"]["points"] is None
    assert {candidate["value"] for candidate in performance_item["score"]["candidates"]} == {2.0, 6.0}

    assert all("REQ-tech" not in item["requirement_ids"] for item in result["items"])
    excluded = {row["requirement_id"]: row["reason"] for row in result["excluded"]}
    assert excluded["REQ-tech"] == "technical"
    assert result["summary"]["technical_excluded"] == 1
    assert result["summary"]["included_requirements"] == 3
    assert result["summary"]["not_applicable_items"] == 0


def test_projection_does_not_mutate_requirements_and_reports_missing_items():
    source = requirement("REQ-one", "资格要求：独立法人", "eligibility", "supplier",
                         source_refs=[ref("BLK-one", "在中华人民共和国境内合法注册", 4, None)])
    before = deepcopy([source])
    result = project_checklist("PRJ-test", [source])
    assert [source] == before
    assert result["items"][0]["status"] == "needs_review"
    assert result["items"][1]["status"] == "missing"
    assert result["items"][1]["source_refs"] == []
    assert result["items"][1]["questions"]


def test_explicit_no_specific_qualification_marks_municipal_template_not_applicable():
    result = project_checklist(
        "PRJ-test",
        [requirement("REQ-one", "资格要求：独立法人", "eligibility", "supplier")],
        explicit_no_specific=True,
    )
    municipal = [item for item in result["items"] if item["item_key"] in {"q10", "q11", "q12", "q13"}]
    assert all(item["status"] == "not_applicable" for item in municipal)
    assert all(item["source_refs"] == [] for item in municipal)
    assert result["summary"]["not_applicable_items"] == 4
    # The other 13 baseline rows (8 general + 5 commercial) are genuinely
    # unmatched by this one-item fixture and must stay distinct from 不适用.
    assert result["summary"]["missing_items"] == 13


def test_not_applicable_keeps_scope_source_reference():
    scope_ref = ref("BLK-scope", "本项目的特定资格要求：无。", 4, "1")
    result = project_checklist(
        "PRJ-test",
        [requirement("REQ-one", "资格要求：独立法人", "eligibility", "supplier")],
        explicit_no_specific=True,
        not_applicable_ref=scope_ref,
    )
    municipal = next(item for item in result["items"] if item["item_key"] == "q10")
    assert municipal["status"] == "not_applicable"
    assert municipal["source_refs"] == [{
        **scope_ref,
        "requirement_id": None,
    }]


def test_no_requirements_route_is_read_only(env):
    db, client, _ = env
    project = create(client, "checklist-empty")
    response = client.get(f"/api/v1/projects/{project['project_id']}/checklist")
    assert response.status_code == 200, response.text
    validate("ChecklistProjection", response.json())
    assert response.json()["status"] == "no_requirements"
    assert response.json()["items"] == []
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("select count(*) from requirements").scalar() == 0


def test_verification_aggregation_is_conservative_and_does_not_promote_stale_results():
    source = requirement("REQ-tax", "依法缴纳税收", "eligibility", "supplier")
    result = project_checklist("PRJ-test", [source], matrix={"items": []})
    tax = next(item for item in result["items"] if item["item_key"] == "q04")
    assert tax["verification"]["status"] == "not_verified"
    matrix = {"items": [{
        "requirement_id": "REQ-tax", "validity": "current",
        "action_state": "ready_for_review", "review_state": "pending",
        "result": {"check_state": "supported", "check_id": "CHK-1"},
    }]}
    supported = project_checklist("PRJ-test", [source], matrix=matrix)
    assert next(item for item in supported["items"] if item["item_key"] == "q04")["verification"]["status"] == "supported"
    matrix["items"][0]["validity"] = "stale"
    stale = project_checklist("PRJ-test", [source], matrix=matrix)
    assert next(item for item in stale["items"] if item["item_key"] == "q04")["verification"]["status"] == "needs_review"
    matrix["items"][0]["validity"] = "current"
    matrix["items"][0]["result"]["check_state"] = "partial"
    partial = project_checklist("PRJ-test", [source], matrix=matrix)
    assert next(item for item in partial["items"] if item["item_key"] == "q04")["verification"]["status"] == "partial"
