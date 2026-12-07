"""Two-class board contract: fixed material catalog first, attention otherwise.

These fixtures reproduce the material classes found in the two 1207 tender
markdown extracts.  They assert catalog coverage, not model accuracy, and keep
the important business rule that a material clause is never repeated as a bid
attention row.
"""
from app.services.requirement_board import project_requirement_board
from test_s02 import env


def requirement(requirement_id, title, conditions=(), category="eligibility",
                domain="supplier", proof_forms=(), review_state="pending"):
    return {
        "requirement_id": requirement_id,
        "revision": 1,
        "content_hash": f"hash-{requirement_id}",
        "title": title,
        "category": category,
        "requirement_domain": domain,
        "handling_type": "evidence",
        "proof_forms": list(proof_forms),
        "subject_role": "bidder",
        "expected_material_types": [],
        "conditions": [
            {"condition_key": f"c{index}", "description": text, "source_refs": []}
            for index, text in enumerate(conditions)
        ],
        "logic": None,
        "source_refs": [],
        "phase": "bid",
        "ambiguities": [],
        "review_state": review_state,
    }


def basic_qualification():
    return requirement("REQ-BASIC", "资格要求", [
        "在中华人民共和国境内合法注册或登记的独立法人，提供营业执照",
        "具有良好的商业信誉和健全的财务会计制度，提供经审计的财务报告或银行资信证明",
        "具有履行合同所必需的设备和专业技术能力",
        "有依法缴纳税收良好记录，提供六个月内任意一个月缴税凭证",
        "社会保障资金的良好记录，提供六个月内任意一个月社保缴纳凭证",
        "参加政府采购活动前三年内没有重大违法记录，提供承诺函",
        "不得被列入失信被执行人，提供信用中国查询截图",
        "不得被列入重大税收违法案件当事人名单，提供信用中国查询截图",
        "不得被列入政府采购严重违法失信行为记录名单，提供信用中国查询截图",
    ])


def test_first_tender_material_union_is_projected_and_attention_is_separate():
    performance = requirement(
        "REQ-PERF", "近三年同类信息化设备供货业绩", category="scoring",
        domain="commercial", proof_forms=["合同复印件", "验收报告"],
    )
    technical = requirement(
        "REQ-TECH", "技术参数响应评分（30分）", category="scoring", domain="commercial",
    )
    procedural = requirement(
        "REQ-PROC", "投标文件应完整、签署并密封", category="submission", domain="commercial",
    )
    board = project_requirement_board(
        "PRJ-1", [basic_qualification(), performance, technical, procedural],
    )
    assert [item["item_key"] for item in board["material_items"]] == [
        "q01", "q02", "q03", "q04", "q05", "q06", "q07", "q08", "q09", "c02",
    ]
    assert [item["title"] for item in board["attention_items"]] == [
        "技术参数响应评分（30分）", "投标文件应完整、签署并密封",
    ]
    assert board["summary"]["material_requirements"] == 2
    assert board["summary"]["attention_requirements"] == 2
    assert all(item["standard_content"] for item in board["material_items"])
    assert all(item["review_state"] == "pending" for item in board["material_items"])


def test_second_tender_specific_qualification_and_personnel_are_covered():
    qualifications = requirement("REQ-QUAL", "资质资格要求", [
        "在中华人民共和国境内依法注册，具有独立法人资格，持有有效的营业执照",
        "投标人应具备电子与智能化工程专业承包一级资质，工程设计综合甲级或工程设计电子通信广电行业（电子工程）甲级或建筑智能化系统设计专项甲级资质",
        "具有有效的施工企业安全生产许可证",
    ])
    performance = requirement(
        "REQ-PERF2", "业绩要求", category="scoring", domain="commercial",
        proof_forms=["合同", "验收报告"],
    )
    finance = requirement("REQ-FIN", "财务要求", [
        "财务状况良好，需提供近3年度经审计的标准无保留意见的财务报告",
    ])
    credit = requirement("REQ-CREDIT", "信誉要求", [
        "提供投标截止时间十日内在“中国执行信息公开网”网站中未被列入失信被执行人名单的网页截图",
        "提供投标截止时间十日内在“国家企业信用信息公示系统”网站中未被列入严重违法失信企业名单的网页截图",
    ])
    people = requirement("REQ-PEOPLE", "人员要求", [
        "项目经理具有注册在本单位的机电工程或通信与广电工程专业一级注册建造师证书，具有安全生产考核合格证书(B证)，从业年限不低于3年",
        "设计负责人具有机电工程或电子信息相关专业高级及以上职称证书，或信息系统项目管理师证书，且为本单位在职人员，从业年限不低于3年",
        "技术负责人具有注册在本单位的机电工程或通信与广电工程专业一级注册建造师证书或信息系统项目管理师证书，从业年限不低于3年",
        "项目运营团队不低于10人，其中运营负责人至少具备1项类似项目运营业绩，投标人需提供运营人员承诺函",
    ])
    board = project_requirement_board("PRJ-2", [qualifications, performance, finance, credit, people])
    keys = [item["item_key"] for item in board["material_items"]]
    assert keys == [
        "q01", "q02", "q07", "q10", "q11", "q12", "q13", "q14", "q15", "q16", "q17", "c02",
    ]
    q11 = next(item for item in board["material_items"] if item["item_key"] == "q11")
    assert "电子与智能化工程专业承包一级资质" in q11["project_content"]
    q14 = next(item for item in board["material_items"] if item["item_key"] == "q14")
    assert "安全生产考核合格证书(B证)" in q14["project_content"]
    assert board["attention_items"] == []


def test_material_catalog_precedence_never_duplicates_a_material_requirement():
    # "技术负责人" is a material personnel item even though the title contains
    # 技术; it must not be pushed into attention just because of that word.
    people = requirement("REQ-TECH-LEAD", "技术负责人资格", [
        "技术负责人具有一级注册建造师证书，且为本单位在职人员",
    ])
    board = project_requirement_board("PRJ-3", [people])
    assert [item["item_key"] for item in board["material_items"]] == ["q16"]
    assert board["attention_items"] == []
    assert board["summary"]["material_requirements"] == 1


def test_review_state_and_verification_are_aggregated_conservatively():
    one = requirement("REQ-ONE", "依法缴纳税收", review_state="confirmed")
    two = requirement("REQ-TWO", "提供纳税证明", review_state="pending")
    board = project_requirement_board(
        "PRJ-4", [one, two],
        matrix={"items": [{
            "requirement_id": "REQ-ONE", "validity": "current",
            "action_state": "ready_for_review", "review_state": "pending",
            "result": {"check_state": "supported", "check_id": "CHK-1"},
        }]},
    )
    tax = next(item for item in board["material_items"] if item["item_key"] == "q04")
    assert tax["review_state"] == "pending"
    assert tax["verification"]["status"] == "needs_review"
    assert tax["verification"]["counts"]["supported"] == 1


def test_batch_review_confirms_all_linked_requirements_and_replays(env):
    """Item review is one row but several stored requirements; both must move."""
    from io import BytesIO

    from openpyxl import load_workbook
    from sqlalchemy import insert, select, update
    from app.models import projects, requirements
    from app.services.requirements import basis
    from app.tasks.store import JobStore
    from test_s02 import create as create_project

    db, client, settings = env
    project = create_project(client, key="board-review-project")
    pid = project["project_id"]
    job = JobStore(db).enqueue(pid, "extract_requirements", {}, "board-review-seed")
    with db.transaction() as connection:
        current = connection.execute(select(projects).where(projects.c.id == pid)).mappings().one()
        connection.execute(update(projects).where(projects.c.id == pid).values(
            current_requirement_job_id=job["job_id"], input_revision=2,
        ))
        provenance = {"basis_hash": basis(current), "pins": {}}
        for rid, title in (("REQ-A", "依法缴纳税收"), ("REQ-B", "提供纳税证明")):
            connection.execute(insert(requirements).values(
                requirement_id=rid, revision=1, project_id=pid, title=title,
                category="eligibility", subject_role="bidder", expected_material_types_json=[],
                requirement_domain="supplier", handling_type="evidence", proof_forms_json=[],
                extraction_job_id=job["job_id"], provenance_json=provenance,
                conditions_json=[], logic_json=None, source_refs_json=[], phase="bid",
                ambiguities_json=[], content_hash=f"hash-{rid}",
            ))
    board = client.get(f"/api/v1/projects/{pid}/requirement-board").json()
    material = next(item for item in board["material_items"] if item["item_key"] == "q04")
    pending_export = client.post(
        f"/api/v1/projects/{pid}/requirement-board/export",
        json={"material_keys": [material["item_key"]], "attention_keys": []},
    )
    assert pending_export.status_code == 200, pending_export.text
    workbook = load_workbook(BytesIO(pending_export.content), read_only=True)
    row = list(workbook["材料核验要求"].iter_rows(min_row=2, max_row=2, values_only=True))[0]
    assert row[8] == "待复核"
    revision = client.get(f"/api/v1/projects/{pid}").json()["input_revision"]
    body = {
        "requirement_ids": ["REQ-A", "REQ-B"],
        "expected_input_revision": revision,
        "decision": "confirm",
        "note": "整行确认",
    }
    response = client.post(
        f"/api/v1/projects/{pid}/reviews/batch", json=body,
        headers={"Idempotency-Key": "board-review-batch"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2
    listing = client.get(f"/api/v1/projects/{pid}/requirements").json()
    assert {item["requirement_id"]: item["review_state"] for item in listing["items"]} == {
        "REQ-A": "confirmed", "REQ-B": "confirmed",
    }
    replay = client.post(
        f"/api/v1/projects/{pid}/reviews/batch", json=body,
        headers={"Idempotency-Key": "board-review-batch"},
    )
    assert replay.json() == response.json()
    confirmed_export = client.post(
        f"/api/v1/projects/{pid}/requirement-board/export",
        json={"material_keys": [material["item_key"]], "attention_keys": []},
    )
    workbook = load_workbook(BytesIO(confirmed_export.content), read_only=True)
    row = list(workbook["材料核验要求"].iter_rows(min_row=2, max_row=2, values_only=True))[0]
    assert row[8] == "已确认"


def test_empty_project_has_no_fake_catalog_rows_and_cannot_export(env):
    """No catalogue entry may become a missing template row in an empty project."""
    _, client, _ = env
    from test_s02 import create as create_project

    pid = create_project(client, key="board-empty-project")["project_id"]
    response = client.get(f"/api/v1/projects/{pid}/requirement-board")
    assert response.status_code == 200, response.text
    board = response.json()
    assert board["status"] == "no_requirements"
    assert board["material_items"] == [] and board["attention_items"] == []
    assert client.post(
        f"/api/v1/projects/{pid}/requirement-board/export",
        json={"all_items": True},
    ).status_code == 422
