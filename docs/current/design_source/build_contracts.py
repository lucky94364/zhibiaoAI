"""Build platform-independent DESIGN contracts, not application code."""
from copy import deepcopy
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "contracts"
OUT.mkdir(exist_ok=True)
S = {}


def ref(name):
    return {"$ref": "#/$defs/" + name}


def array(item):
    return {"type": "array", "items": item}


def obj(properties, required=None, extra=False):
    return {"type": "object", "properties": properties, "required": list(properties) if required is None else required, "additionalProperties": extra}


def enum(*values):
    return {"type": "string", "enum": list(values)}


def nullable(value):
    return {"anyOf": [value, {"type": "null"}]}


text = {"type": "string"}
nonempty = {"type": "string", "minLength": 1}
integer = {"type": "integer", "minimum": 0}
revision = {"type": "integer", "minimum": 1}
boolean = {"type": "boolean"}
json_object = {"type": "object"}
strings = array(text)
S["Id"] = nonempty
S["Timestamp"] = {"type": "string", "format": "date-time"}
S["Context"] = obj({"bidder_name": nonempty, "project_leader": nonempty, "deadline": ref("Timestamp"), "timezone": nonempty, "consortium_members": strings}, ["bidder_name", "project_leader", "deadline", "timezone"])
S["DraftContext"] = deepcopy(S["Context"])
for key in ("bidder_name","project_leader","deadline"):
    S["DraftContext"]["properties"][key]=nullable(S["Context"]["properties"][key])
S["DraftContext"]["required"]=[]
S["AIContext"] = deepcopy(S["DraftContext"])
S["AIContext"]["properties"]["deadline_date"] = nullable({"type": "string", "format": "date"})
S["AIContext"]["required"].append("deadline_date")
S["Scope"] = obj({"label": nonempty, "source_clause_labels": strings, "section_titles": strings}, ["label"])
S["Scope"]["properties"].update({"requirement_domains": array(enum("supplier", "commercial", "unknown")), "selection_mode": enum("human_selected", "section_extraction")})
S["SourceMethod"] = enum("native_text", "ocr", "manual_correction", "visual_observation")
S["SourceRef"] = obj({"block_id": ref("Id"), "quote": nonempty, "source_method": ref("SourceMethod")}, ["block_id", "quote"])
S["SourceRef"]["description"] = "source_method由后端按正式源块派生；视觉观察quote不是OCR逐字原文。"
S["SourceBlock"] = obj({"block_id": ref("Id"), "file_id": ref("Id"), "parse_job_id": ref("Id"), "page_index": nullable(revision), "printed_page_label": nullable(text), "section": nullable(text), "text": text, "method": ref("SourceMethod"), "bbox": nullable(json_object), "quality": json_object}, ["block_id", "file_id", "parse_job_id", "page_index", "text", "method", "bbox", "quality"])
S["SourceBlock"]["properties"].update({"document_artifact_id": nullable(ref("Id")), "native_anchor": nullable(json_object), "visual_asset_id": nullable(ref("Id"))})
fraction = {"type": "number", "minimum": 0, "maximum": 1}
extent = {"type": "number", "exclusiveMinimum": 0, "maximum": 1}
S["NormalizedVisualRegion"] = obj({"x": fraction, "y": fraction, "width": extent, "height": extent})
S["NormalizedVisualRegion"]["description"] = "资产图像左上原点的归一化区域；服务端另验x+width<=1、y+height<=1并按变换回原图。null区域仅支持整页定位。"
S["VisualAsset"] = obj({"asset_id": ref("Id"), "file_id": ref("Id"), "parse_job_id": ref("Id"), "document_artifact_id": nullable(ref("Id")), "page_index": revision, "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "width": revision, "height": revision, "rotation": {"type": "integer", "enum": [0, 90, 180, 270]}, "source_transform": json_object})
S["VisualAsset"]["description"] = "不可变受控图像清单，不是图片内容；VisualAssetResolver另按已验证协议实际交付图像。source_transform保存原图/冻结页与旋转裁剪映射；不接收客户端任意URL。"
S["MaterialPageManifest"] = obj({"file_id": ref("Id"), "parse_job_id": ref("Id"), "page_index": revision, "asset_id": nullable(ref("Id")), "image_state": enum("ready", "failed"), "ocr_state": enum("succeeded", "empty", "failed", "not_configured"), "issues": strings})
S["MultimodalMaterialInput"] = obj({"prompt_version": nonempty, "material_types": {"type": "array", "minItems": 1, "items": nonempty}, "field_definitions": json_object, "blocks": array(ref("SourceBlock")), "visual_assets": {"type": "array", "minItems": 1, "items": ref("VisualAsset")}, "page_manifest": {"type": "array", "minItems": 1, "items": ref("MaterialPageManifest")}})
S["MultimodalMaterialInput"]["description"] = "后端内部输入，非集团协议；按prompt_version加载提示词，与实际图像、OCR/原生文本联合交付。逐页含失败清单，资产允许集/版本/交付/处理覆盖仍需服务端校验。"
S["VisualObservationCandidate"] = obj({"observation_key": nonempty, "asset_id": ref("Id"), "region": nullable(ref("NormalizedVisualRegion")), "observation": nonempty, "state": enum("clear", "unclear", "conflicting"), "ocr_block_ids": strings, "questions": strings})
S["VisualObservationPointer"] = obj({"observation_key": nonempty})
S["ProjectCreate"] = obj({"name": nonempty, "context": ref("DraftContext"), "scope": ref("Scope")}, ["name"])
S["Project"] = obj({"project_id": ref("Id"), "name": nonempty, "context": ref("DraftContext"), "scope": ref("Scope"), "input_revision": revision, "state": enum("preparing", "reviewing", "ready_in_scope", "abandoned", "archived"), "current_verification_job_id": nullable(ref("Id")), "created_at": ref("Timestamp"), "updated_at": ref("Timestamp")})
S["ProjectPatch"] = obj({"expected_input_revision": revision, "name": nonempty, "context": ref("DraftContext"), "scope": ref("Scope")}, ["expected_input_revision"])
status = enum("available", "unavailable", "not_configured", "unknown")
S["Capabilities"] = obj({"ai_provider": enum("mock", "haier_workflow", "internal_model"), "is_simulated": boolean, "parser_pdf": status, "ocr": status, "word_converter": status, "storage": status, "database": status, "workflow_api": status})
export_kind = enum("requirements_list", "report", "reviewed_bundle", "annotated_tender")
S["Capabilities"]["properties"]["export_kinds"] = array(export_kind)
S["Capabilities"]["properties"]["material_multimodal"] = status
S["Capabilities"]["properties"]["model_api"] = status
S["FileRecord"] = obj({"file_id": ref("Id"), "project_id": ref("Id"), "logical_file_id": ref("Id"), "version_no": revision, "replaces_file_id": nullable(ref("Id")), "source_kind": enum("tender", "material"), "original_name": nonempty, "relative_path": text, "sha256": text, "active_state": enum("pending", "active", "superseded", "disabled"), "parse_state": enum("pending", "processing", "succeeded", "partial", "failed"), "page_count": nullable(integer), "error": nullable(json_object)})
for field in ("current_parse_job_id", "latest_material_job_id", "supplement_operation_id"):
    S["FileRecord"]["properties"][field] = nullable(ref("Id"))
S["FileDetail"] = obj({"file": ref("FileRecord"), "blocks": array(ref("SourceBlock")), "issues": strings})
S["FileDetail"]["properties"].update({"visual_assets": array(ref("VisualAsset")), "page_manifest": array(ref("MaterialPageManifest"))})
S["Fact"] = obj({"fact_id": ref("Id"), "field_key": nonempty, "raw_value": {}, "normalized_value": {}, "unit": nullable(text), "extraction_state": enum("clear", "absent", "unclear", "conflicting"), "source_refs": array(ref("SourceRef"))})
S["FactCandidate"] = deepcopy(S["Fact"])
del S["FactCandidate"]["properties"]["fact_id"]
S["FactCandidate"]["required"].remove("fact_id")
S["FactCandidate"]["properties"]["visual_refs"] = array(ref("VisualObservationPointer"))
S["FactCandidate"]["description"] = "非空事实至少有有效source_refs或visual_refs；后者只关联本响应观察键，后端校验并生成正式源块后改成Fact.source_refs。"
S["Condition"] = obj({"condition_key": nonempty, "description": nonempty, "field_key": nonempty, "operator": enum("eq", "gte", "lte", "in", "eq_context", "gte_context_date", "lte_context_date", "semantic", "unknown"), "expected": {}, "unit": nullable(text), "source_refs": array(ref("SourceRef"))})
S["Logic"] = {"anyOf": [nonempty, obj({"all": {"type": "array", "minItems": 1, "items": ref("Logic")}}), obj({"any": {"type": "array", "minItems": 1, "items": ref("Logic")}})]}
S["RequirementCandidate"] = obj({"title": nonempty, "category": enum("eligibility", "disqualification", "scoring", "submission", "delivery", "unknown"), "subject_role": nonempty, "expected_material_types": strings, "conditions": array(ref("Condition")), "logic": ref("Logic"), "phase": enum("bid", "delivery", "unknown"), "source_refs": array(ref("SourceRef")), "ambiguities": strings})
S["RequirementCandidate"]["properties"].update({"requirement_domain": enum("supplier", "commercial", "unknown"), "handling_type": enum("evidence", "response", "future_obligation", "unknown"), "proof_forms": strings})
S["RequirementCandidate"]["required"] += ["requirement_domain", "handling_type", "proof_forms"]
S["Requirement"] = deepcopy(S["RequirementCandidate"])
S["Requirement"]["properties"].update({"requirement_id": ref("Id"), "revision": revision, "review_state": enum("pending", "confirmed", "stale"), "content_hash": text})
S["Requirement"]["required"] += ["requirement_id", "revision", "review_state", "content_hash"]
S["RequirementUpdate"] = obj({"expected_revision": revision, "candidate": ref("RequirementCandidate")})
material_type = enum("business_license", "qualification_certificate", "personnel_certificate", "financial_report", "performance_contract", "product_document", "bank_credit_proof", "tax_payment_proof", "social_security_proof", "credit_query", "performance_acceptance", "invoice", "commitment", "commercial_response", "performance_package", "unknown")
S["MaterialCandidate"] = obj({"material_type": material_type, "title": nonempty, "entity_name": nullable(text), "person_name": nullable(text), "product_model": nullable(text), "source_block_ids": strings, "facts": array(ref("FactCandidate")), "questions": strings})
S["MaterialCandidate"]["properties"]["labels"] = array(material_type)
S["MaterialCandidate"]["properties"]["visual_asset_ids"] = strings
S["MaterialCandidate"]["required"].append("labels")
S["Material"] = deepcopy(S["MaterialCandidate"])
S["Material"]["properties"]["facts"] = array(ref("Fact"))
S["Material"]["properties"].update({"material_id": ref("Id"), "file_ids": array(ref("Id")), "extraction_job_id": nullable(ref("Id")), "artifact_state": enum("current", "superseded"), "extraction_state": enum("usable", "partial", "needs_review", "failed"), "content_hash": text})
S["Material"]["properties"]["supersedes_material_id"] = nullable(ref("Id"))
S["MaterialMember"] = obj({"material_id": ref("Id"), "role": enum("canonical", "supporting", "duplicate_view")})
S["Material"]["properties"].update({"relation_kind": enum("atomic", "same_document", "evidence_set", "duplicate_views"), "group_members": array(ref("MaterialMember")), "canonical_member_id": nullable(ref("Id")), "provenance": json_object})
S["Material"]["required"] += ["material_id", "file_ids", "extraction_job_id", "artifact_state", "extraction_state", "content_hash"]
S["MaterialClassificationRequest"] = obj({"expected_input_revision": revision, "material_type": material_type, "labels": array(material_type), "reason": nonempty})
S["MaterialGroupRequest"] = obj({"expected_input_revision": revision, "title": nonempty, "material_type": material_type, "member_material_ids": {"type": "array", "minItems": 2, "items": ref("Id")}, "relation_kind": enum("same_document", "evidence_set", "duplicate_views"), "canonical_member_id": nullable(ref("Id")), "reason": nonempty}, ["expected_input_revision", "title", "material_type", "member_material_ids", "relation_kind", "reason"])
S["MaterialGroupRequest"]["properties"]["supersedes_material_id"] = nullable(ref("Id"))
S["MaterialGroupingSuggestion"] = obj({"member_block_ids": strings, "member_asset_ids": strings, "visual_refs": array(ref("VisualObservationPointer")), "relation_kind": enum("same_document", "evidence_set", "duplicate_views"), "reason": nonempty, "source_refs": array(ref("SourceRef"))}, ["relation_kind", "reason", "source_refs"])
S["MaterialGroupingSuggestion"]["description"] = "至少两个可解析的独立成员，基于block或asset定位候选；依据为source_refs或visual_refs，跨字段由服务端校验；仅建议，人确认后建组。"
S["MaterialEvidenceRef"] = obj({"kind": enum("material"), "material_id": ref("Id"), "fact_id": ref("Id"), "block_id": ref("Id"), "quote": nonempty}, ["material_id", "fact_id", "block_id", "quote"])
S["ResponseCreateRequest"] = obj({"expected_input_revision": revision, "requirement_id": ref("Id"), "requirement_revision": revision, "expected_response_revision": nullable(revision), "declared_text": nonempty}, ["expected_input_revision", "requirement_id", "requirement_revision", "declared_text"])
S["ResponseRecord"] = obj({"response_id": ref("Id"), "project_id": ref("Id"), "revision": revision, "requirement_id": ref("Id"), "requirement_revision": revision, "declared_text": nonempty, "source_kind": enum("user_declaration"), "actor_id": nonempty, "created_at": ref("Timestamp"), "content_hash": nonempty, "supersedes_response_id": nullable(ref("Id"))})
S["ResponseEvidenceRef"] = obj({"kind": enum("response_record"), "response_id": ref("Id"), "revision": revision, "quote": nonempty})
S["ResponseEvidenceRef"]["description"] = "P1 only: 用户声明来源，不证明签章、外部事实或已履约；P0必须拒绝此证据种类。"
S["EvidenceRef"] = {"anyOf": [ref("MaterialEvidenceRef"), ref("ResponseEvidenceRef")]}
S["ConditionResult"] = obj({"condition_key": nonempty, "state": enum("pass", "fail", "unknown", "not_applicable"), "reason": nonempty, "evidence_refs": array(ref("EvidenceRef"))})
S["SupplementAdvice"] = obj({"material_type": text, "subject": text, "required_content": text, "suggested_role": text})
check_state = enum("supported", "partial", "missing", "contradicted", "needs_review")
S["AICheckResponse"] = obj({"requirement_id": ref("Id"), "check_state": check_state, "condition_results": array(ref("ConditionResult")), "conflicts": strings, "issues": strings, "supplement_requests": array(ref("SupplementAdvice"))})
S["CheckResult"] = deepcopy(S["AICheckResponse"])
S["CheckResult"]["properties"].update({"check_id": ref("Id"), "job_id": ref("Id"), "snapshot_id": ref("Id"), "requirement_revision": revision, "candidate_material_ids": array(ref("Id")), "dependency_hash": text, "provider": enum("mock", "haier_workflow", "internal_model"), "is_simulated": boolean, "created_at": ref("Timestamp")})
S["CheckResult"]["properties"]["provenance"] = json_object
S["CheckResult"]["required"] += ["check_id", "job_id", "snapshot_id", "requirement_revision", "candidate_material_ids", "dependency_hash", "provider", "is_simulated", "created_at"]
S["CheckView"] = obj({"requirement_id": ref("Id"), "requirement_revision": revision, "result": nullable(ref("CheckResult")), "binding_kind": enum("computed", "reused", "pending", "action_only"), "validity": enum("current", "stale", "historical", "pending"), "review_state": enum("pending", "confirmed", "stale"), "review_record_id": nullable(ref("Id")), "reuse_reason": nullable(text)})
S["CheckView"]["properties"]["action_state"] = enum("awaiting_material", "awaiting_response", "awaiting_clarification", "future_reminder", "ready_for_review", "done")
S["CheckView"]["properties"]["action_reason"] = nullable(text)
S["CheckView"]["required"].append("action_state")
S["CheckMatrix"] = obj({"project_id": ref("Id"), "input_revision": revision, "verification_job_id": nullable(ref("Id")), "snapshot_id": nullable(ref("Id")), "items": array(ref("CheckView")), "coverage": json_object, "has_stale": boolean, "is_simulated": boolean})
job_state = enum("queued", "running", "succeeded", "failed", "interrupted", "cancelled")
S["JobAccepted"] = obj({"job_id": ref("Id"), "state": job_state, "snapshot_id": nullable(ref("Id"))})
S["Job"] = obj({"job_id": ref("Id"), "project_id": ref("Id"), "kind": enum("parse", "extract_requirements", "extract_materials", "verify", "supplement", "export"), "state": job_state, "snapshot_id": nullable(ref("Id")), "progress": json_object, "output": nullable(json_object), "error": nullable(json_object), "attempt": revision, "parent_job_id": nullable(ref("Id"))})
S["ParseRequest"] = obj({"force": boolean}, [])
S["ExtractionRequest"] = obj({"file_ids": {"type": "array", "items": ref("Id"), "minItems": 1}, "expected_input_revision": revision, "scope": ref("Scope")}, ["file_ids", "expected_input_revision"])
S["ExtractionRequest"]["properties"]["strategy"] = enum("legacy", "semantic_v2")
S["VerifyRequest"] = obj({"requirement_ids": {"type": "array", "items": ref("Id"), "minItems": 1}, "recheck_requirement_ids": array(ref("Id")), "expected_input_revision": revision}, ["requirement_ids", "expected_input_revision"])
S["MaterialCorrectionRequest"] = obj({"expected_input_revision": revision, "reason": nonempty, "corrections": {"type": "array", "minItems": 1, "items": obj({"fact_id": ref("Id"), "source_block_id": ref("Id"), "transcription_text": nonempty, "normalized_value": {}, "unit": nullable(text)})}})
S["ReviewRequest"] = obj({"target_kind": enum("requirement", "check"), "target_id": ref("Id"), "target_revision": nullable(revision), "expected_input_revision": revision, "decision": enum("confirm", "request_changes"), "note": text})
S["ReviewRecord"] = obj({"review_id": ref("Id"), "target_kind": enum("requirement", "check"), "target_id": ref("Id"), "target_revision": nullable(revision), "decision": enum("confirm", "request_changes"), "note": text, "actor_id": nonempty, "created_at": ref("Timestamp")})
S["SupplementRequest"] = obj({"operation": enum("add", "replace"), "new_file_ids": {"type": "array", "items": ref("Id"), "minItems": 1}, "target_file_id": nullable(ref("Id")), "expected_input_revision": revision, "reason": text}, ["operation", "new_file_ids", "expected_input_revision", "reason"])
S["SupplementOperation"] = obj({"operation_id": ref("Id"), "operation": enum("add", "replace"), "state": enum("pending", "processing", "committed", "rechecking", "completed", "failed", "recheck_failed"), "job_id": ref("Id"), "target_file_id": nullable(ref("Id")), "new_file_ids": array(ref("Id")), "affected_requirement_ids": array(ref("Id")), "error": nullable(json_object)})
S["SupplementOperation"]["properties"]["details"] = json_object
S["ExportRequest"] = obj({"kind": export_kind, "expected_input_revision": revision, "requirement_ids": {"type": "array", "items": ref("Id"), "minItems": 1}, "annotation_policy": enum("allow_page_index", "require_precise")}, ["kind", "expected_input_revision", "requirement_ids"])
S["ExportRecord"] = obj({"export_id": ref("Id"), "job_id": ref("Id"), "snapshot_id": nullable(ref("Id")), "kind": export_kind, "state": enum("queued", "running", "succeeded", "failed"), "is_simulated": boolean, "download_url": nullable(text), "error": nullable(json_object), "source_bindings": array(json_object), "warnings": strings}, ["export_id", "job_id", "snapshot_id", "kind", "state", "is_simulated", "download_url", "error"])
S["DecisionRequest"] = obj({"decision": enum("abandoned", "archived"), "reason": nonempty, "expected_input_revision": revision})
S["Error"] = obj({"error": obj({"code": nonempty, "message": nonempty, "retryable": boolean, "details": json_object}), "request_id": nonempty})
S["AIRequirementsResponse"] = obj({"candidates": array(ref("RequirementCandidate")), "questions": strings, "processed_block_ids": strings, "unresolved_block_ids": strings})
S["AIMaterialsResponse"] = obj({"material_candidates": array(ref("MaterialCandidate")), "questions": strings, "unclassified_block_ids": strings, "visual_observations": array(ref("VisualObservationCandidate")), "processed_asset_ids": strings, "unresolved_asset_ids": strings})
S["AIMaterialsResponse"]["properties"]["group_suggestions"] = array(ref("MaterialGroupingSuggestion"))
S["Health"] = obj({"status": enum("ok"), "version": nonempty, "timestamp": ref("Timestamp")})
S["JobSummary"] = obj({**{k:deepcopy(v) for k,v in S["Job"]["properties"].items() if k not in ("snapshot_id", "output")}, "created_at": ref("Timestamp"), "owner_operation_id": nullable(ref("Id"))})
S["TenderIntake"] = obj({"project_id": ref("Id"), "intake": nullable(json_object)})
S["ProjectActivity"] = obj({"jobs": array(ref("JobSummary")), "operations": array(ref("SupplementOperation")), "history_limit": integer})
S["SourceLocation"] = obj({"file": ref("FileRecord"), "block": ref("SourceBlock")})
for name in ["Project", "FileRecord", "Requirement", "Material", "ResponseRecord"]:
    S[name + "List"] = obj({"items": array(ref(name)), "total": integer})
S["RequirementExtractionInfo"] = obj({"extraction_job_id": ref("Id"), "provider": nonempty, "is_simulated": boolean,
    "scope": ref("Scope"), "coverage": json_object, "questions": strings, "snapshot_hash": nonempty})
S["RequirementList"]["properties"]["extraction"] = nullable(ref("RequirementExtractionInfo"))

domain = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "https://zhb.example.invalid/design/v2/domain.schema.json", "title": "智标AI招标要求与材料核验设计数据类型 V2.1（契约2.1.1，多模态增补）", "$defs": S}
(OUT / "domain.schema.json").write_text(json.dumps(domain, ensure_ascii=False, indent=2), encoding="utf-8")


def openapi_refs(value):
    if isinstance(value, dict):
        return {k: (v.replace("#/$defs/", "#/components/schemas/") if k == "$ref" else openapi_refs(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [openapi_refs(v) for v in value]
    return value


def oref(name):
    return {"$ref": "#/components/schemas/" + name}


paths = {}


def endpoint(path, method, operation, output, status_code=200, request=None, binary=None, query=None, multipart=False):
    parameters = []
    import re
    for key in re.findall(r"\{([^}]+)\}", path):
        parameters.append({"name": key, "in": "path", "required": True, "schema": revision if key == "page_index" else nonempty})
    if method in {"post", "put", "patch"}:
        parameters += [{"name": "Idempotency-Key", "in": "header", "required": True, "schema": nonempty}, {"name": "X-Actor-Id", "in": "header", "required": False, "schema": {"type": "string", "default": "demo-user"}, "description": "本机试验操作标签，不是认证"}]
    for name, schema in query or []:
        parameters.append({"name": name, "in": "query", "required": False, "schema": schema})
    content = {binary: {"schema": {"type": "string", "format": "binary"}}} if binary else {"application/json": {"schema": oref(output)}}
    entry = {"operationId": operation, "summary": operation, "parameters": parameters, "responses": {str(status_code): {"description": "设计成功响应；技术成功不等于条件满足", "content": content}, "default": {"description": "类型化错误", "content": {"application/json": {"schema": oref("Error")}}}}}
    if multipart:
        entry["requestBody"] = {"required": True, "content": {"multipart/form-data": {"schema": obj({"file": {"type": "string", "format": "binary"}, "source_kind": enum("tender", "material"), "relative_path": text}, ["file", "source_kind"])}}}
    elif request:
        entry["requestBody"] = {"required": True, "content": {"application/json": {"schema": oref(request)}}}
    paths.setdefault(path, {})[method] = entry


endpoint("/health", "get", "get_health", "Health")
endpoint("/capabilities", "get", "get_capabilities", "Capabilities")
endpoint("/projects", "get", "list_projects", "ProjectList")
endpoint("/projects", "post", "create_project", "Project", 201, "ProjectCreate")
endpoint("/projects/{project_id}", "get", "get_project", "Project")
endpoint("/projects/{project_id}", "patch", "update_project", "Project", request="ProjectPatch")
endpoint("/tender-intakes", "post", "start_tender_intake", "TenderIntake", 202, multipart=True)
paths["/tender-intakes"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"] = obj({"file":{"type":"string","format":"binary"}})
endpoint("/projects/{project_id}/tender-intake", "get", "get_tender_intake", "TenderIntake")
endpoint("/projects/{project_id}/tender-intake/resume", "post", "resume_tender_intake", "TenderIntake", 202)
paths["/projects/{project_id}/tender-intake/resume"]["post"]["requestBody"]={"required":False,"content":{"application/json":{"schema":obj({"expected_input_revision":nullable(revision)},[])}}}
endpoint("/projects/{project_id}/activity", "get", "get_project_activity", "ProjectActivity")
endpoint("/projects/{project_id}/sources/{block_id}", "get", "get_project_source", "SourceLocation")
endpoint("/projects/{project_id}/files", "get", "list_files", "FileRecordList")
endpoint("/projects/{project_id}/files", "post", "upload_file", "FileRecord", 201, multipart=True)
endpoint("/files/{file_id}", "get", "get_file", "FileDetail")
endpoint("/files/{file_id}/content", "get", "download_file", None, binary="application/octet-stream")
endpoint("/files/{file_id}/pages/{page_index}", "get", "get_page_image", None, binary="image/png")
endpoint("/files/{file_id}/parse", "post", "parse_file", "JobAccepted", 202, "ParseRequest")
endpoint("/jobs/{job_id}", "get", "get_job", "Job")
endpoint("/jobs/{job_id}/retry", "post", "retry_job", "JobAccepted", 202)
endpoint("/projects/{project_id}/requirement-extractions", "post", "extract_requirements", "JobAccepted", 202, "ExtractionRequest")
endpoint("/projects/{project_id}/requirements", "get", "list_requirements", "RequirementList", query=[("include_history", boolean)])
endpoint("/requirements/{requirement_id}", "put", "revise_requirement", "Requirement", request="RequirementUpdate")
endpoint("/projects/{project_id}/material-extractions", "post", "extract_materials", "JobAccepted", 202, "ExtractionRequest")
endpoint("/projects/{project_id}/materials", "get", "list_materials", "MaterialList", query=[("include_history", boolean)])
endpoint("/materials/{material_id}/corrections", "post", "correct_material_fields", "Material", request="MaterialCorrectionRequest")
endpoint("/materials/{material_id}/classification", "post", "revise_material_classification", "Material", request="MaterialClassificationRequest")
endpoint("/projects/{project_id}/material-groups", "post", "create_material_group", "Material", 201, "MaterialGroupRequest")
endpoint("/projects/{project_id}/verifications", "post", "start_verification", "JobAccepted", 202, "VerifyRequest")
endpoint("/projects/{project_id}/checks", "get", "get_check_matrix", "CheckMatrix")
endpoint("/projects/{project_id}/reviews", "post", "review_target", "ReviewRecord", request="ReviewRequest")
endpoint("/projects/{project_id}/supplements", "post", "start_supplement", "SupplementOperation", 202, "SupplementRequest")
endpoint("/supplements/{operation_id}", "get", "get_supplement", "SupplementOperation")
endpoint("/projects/{project_id}/exports", "post", "create_export", "ExportRecord", 202, "ExportRequest")
endpoint("/exports/{export_id}", "get", "get_export", "ExportRecord")
endpoint("/exports/{export_id}/content", "get", "download_export", None, binary="application/zip")
endpoint("/projects/{project_id}/decision", "post", "record_decision", "Project", request="DecisionRequest")
endpoint("/projects/{project_id}/responses", "get", "list_response_records", "ResponseRecordList")
endpoint("/projects/{project_id}/responses", "post", "create_response_record", "ResponseRecord", 201, "ResponseCreateRequest")
for operation in paths["/projects/{project_id}/responses"].values():
    operation["x-priority"] = "P1"
    operation["description"] = "后续增强接口，P0不开放；需追加响应表、快照绑定、证据类型校验和界面。"
openapi = {"openapi": "3.1.0", "info": {"title": "智标AI招标要求与材料核验设计 API", "version": "2.1.1", "description": "目标设计含P0/P1及WF02多模态增补；实际实现以运行时OpenAPI和progress为准。S06要求与S07材料链路已通过mock验证，集团真实模型与图像能力未验收。工作流在项目代码编排。X-Actor-Id仅为本机试验标签。"}, "servers": [{"url": "http://localhost:8000/api/v1", "description": "开发地址；实际已实现子集以运行时OpenAPI和progress为准"}], "paths": paths, "components": {"schemas": openapi_refs(S)}}
(OUT / "openapi.json").write_text(json.dumps(openapi, ensure_ascii=False, indent=2), encoding="utf-8")

# Small, explicitly synthetic in-memory contract fixtures, not OCR outputs.
blocks = [{"block_id": "BLK-T-Q02", "file_id": "DOC-T-EXAMPLE", "parse_job_id": "JOB-PARSE-T", "page_index": 1, "text": "提供拟派负责人持有的项目服务能力证书（模拟），持有人须为林明，所属单位须为投标主体，有效期须覆盖投标截止日期。", "method": "native_text", "bbox": None, "quality": {}}, {"block_id": "BLK-M-PERSON", "file_id": "DOC-M-EXAMPLE", "parse_job_id": "JOB-PARSE-M", "page_index": 1, "text": "项目服务能力证书（模拟）\n持有人：林明。\n所属单位：青禾数智测试有限公司。\n有效期自：2024年1月1日。\n有效期至：2026年10月31日。", "method": "ocr", "bbox": None, "quality": {"fixture_only": True}}]
candidate = {"title": "负责人证书有效性", "category": "eligibility", "subject_role": "leader", "expected_material_types": ["personnel_certificate"], "conditions": [{"condition_key": "C01", "description": "结束日覆盖投标截止日（本契约示例仅含这一条件）", "field_key": "valid_until", "operator": "gte_context_date", "expected": "deadline_date", "unit": None, "source_refs": [{"block_id": "BLK-T-Q02", "quote": "有效期须覆盖投标截止日期"}]}], "logic": {"all": ["C01"]}, "phase": "bid", "source_refs": [{"block_id": "BLK-T-Q02", "quote": "有效期须覆盖投标截止日期"}], "ambiguities": []}
candidate.update({"requirement_domain": "supplier", "handling_type": "evidence", "proof_forms": ["负责人证书"]})
fact = {"field_key": "valid_until", "raw_value": "2026年10月31日", "normalized_value": "2026-10-31", "unit": None, "extraction_state": "clear", "source_refs": [{"block_id": "BLK-M-PERSON", "quote": "有效期至：2026年10月31日"}]}
material = {"material_type": "personnel_certificate", "title": "负责人证书", "entity_name": "青禾数智测试有限公司", "person_name": "林明", "product_model": None, "source_block_ids": ["BLK-M-PERSON"], "facts": [fact], "questions": []}
material["labels"] = ["personnel_certificate"]
fixtures = {
    "project_create.json": {"name": "材料核验模拟项目", "context": {"bidder_name": "青禾数智测试有限公司", "project_leader": "林明", "deadline": "2026-11-30T09:00:00+08:00", "timezone": "Asia/Shanghai"}, "scope": {"label": "模拟Q01-Q04", "source_clause_labels": ["Q01", "Q02", "Q03", "Q04"]}},
    "source_blocks.json": {"note": "合成的内存契约输入，只用于类型与引用校验；不代表真实PDF/OCR输出，不能用于证明OCR效果", "blocks": blocks},
    "ai_requirements_response.json": {"candidates": [candidate], "questions": [], "processed_block_ids": ["BLK-T-Q02"], "unresolved_block_ids": []},
    "ai_materials_response.json": {"material_candidates": [material], "questions": [], "unclassified_block_ids": [], "visual_observations": [], "processed_asset_ids": [], "unresolved_asset_ids": []},
    "ai_check_response.json": {"requirement_id": "REQ-EXAMPLE", "check_state": "contradicted", "condition_results": [{"condition_key": "C01", "state": "fail", "reason": "结束日早于模拟截止日", "evidence_refs": [{"material_id": "MAT-EXAMPLE", "fact_id": "FCT-EXAMPLE", "block_id": "BLK-M-PERSON", "quote": "有效期至：2026年10月31日"}]}], "conflicts": [], "issues": ["证书过期"], "supplement_requests": [{"material_type": "personnel_certificate", "subject": "林明", "required_content": "覆盖要求截止日的有效证书", "suggested_role": "人员资料提供方"}]},
    "supplement_request.json": {"operation": "replace", "new_file_ids": ["DOC-new"], "target_file_id": "DOC-old", "expected_input_revision": 3, "reason": "补充有效证书"},
    "error.json": {"error": {"code": "VERSION_CONFLICT", "message": "输入版本已变化", "retryable": False, "details": {"expected": 3, "current": 4}}, "request_id": "REQ-request-example"}
}
fixtures.update({
    "requirements_export_request.json": {"kind": "requirements_list", "expected_input_revision": 3, "requirement_ids": ["REQ-EXAMPLE"]},
    "material_group_request.json": {"expected_input_revision": 3, "title": "模拟合同连续页", "material_type": "performance_contract", "member_material_ids": ["MAT-page-1", "MAT-page-2"], "relation_kind": "same_document", "reason": "人工核对为同一合同连续页（合成示例）"},
    "response_create_p1.json": {"expected_input_revision": 3, "requirement_id": "REQ-RESPONSE-EXAMPLE", "requirement_revision": 1, "declared_text": "愿按要求提供三年免费质保（合成用户声明，未证明签章）"}
})
# Synthetic metadata only. No image bytes or actual model response are present.
# This exercises local-key -> backend source-ref structure, never visual ability.
visual_asset = {"asset_id": "AST-synthetic-credit", "file_id": "DOC-synthetic-credit", "parse_job_id": "JOB-synthetic-parse", "document_artifact_id": None, "page_index": 1, "sha256": "0" * 64, "width": 1000, "height": 800, "rotation": 0, "source_transform": {"kind": "identity", "coordinate_space": "original_image"}}
visual_region = {"x": 0.2, "y": 0.4, "width": 0.6, "height": 0.2}
visual_text = "结果区域显示暂无记录；查询主体未显示。"
visual_pointer = {"observation_key": "obs-local-1"}
visual_fact = {"field_key": "visible_query_result", "raw_value": "暂无记录", "normalized_value": "no_records_displayed", "unit": None, "extraction_state": "clear", "source_refs": [], "visual_refs": [visual_pointer]}
published_visual_block = {"block_id": "BLK-synthetic-visual", "file_id": visual_asset["file_id"], "parse_job_id": visual_asset["parse_job_id"], "page_index": 1, "text": visual_text, "method": "visual_observation", "bbox": None, "visual_asset_id": visual_asset["asset_id"], "quality": {"visual_asset_id": visual_asset["asset_id"], "producer_job_id": "JOB-synthetic-extraction", "region": visual_region, "model": "synthetic_fixture_only", "prompt_version": "wf02-mm-example-v1", "critical_visual_confirmation_required": True, "note": "合成观察来源，非OCR原文或已核实业务事实"}}
published_visual_fact = {k: deepcopy(v) for k, v in visual_fact.items() if k != "visual_refs"}
published_visual_fact.update({"fact_id": "FCT-synthetic-visible-result", "source_refs": [{"block_id": published_visual_block["block_id"], "quote": "结果区域显示暂无记录", "source_method": "visual_observation"}]})
fixtures["multimodal_material_case.json"] = {
    "note": "完全合成的图像元数据、模型候选与后端映射示例；没有真实图片/调用，零值hash只作占位，不能交付给真实provider或证明视觉能力。主体未知，关键视觉事实未经人工确认，不能支持资格。",
    "input": {"prompt_version": "wf02-mm-example-v1", "material_types": ["credit_query", "unknown"], "field_definitions": {"visible_query_result": "仅记录页面明确可见结果；空白/未加载不等于无记录", "entity_name": "仅页面可见主体，缺失为空"}, "blocks": [], "visual_assets": [visual_asset], "page_manifest": [{"file_id": visual_asset["file_id"], "parse_job_id": visual_asset["parse_job_id"], "page_index": 1, "asset_id": visual_asset["asset_id"], "image_state": "ready", "ocr_state": "empty", "issues": ["合成案例假定图像可用但OCR为空，不代表实际读取成功"]}]},
    "output": {"material_candidates": [{"material_type": "credit_query", "title": "合成信用查询截图", "entity_name": None, "person_name": None, "product_model": None, "source_block_ids": [], "visual_asset_ids": [visual_asset["asset_id"]], "labels": ["credit_query"], "facts": [visual_fact], "questions": ["查询主体未显示，不能绑定投标主体；关键无记录结论待人工对照"]}], "questions": ["仅页面显示结果，不证明实时信用状态或资格通过"], "unclassified_block_ids": [], "visual_observations": [{"observation_key": "obs-local-1", "asset_id": visual_asset["asset_id"], "region": visual_region, "observation": visual_text, "state": "clear", "ocr_block_ids": [], "questions": ["主体不可见"]}], "processed_asset_ids": [visual_asset["asset_id"]], "unresolved_asset_ids": []},
    "published_blocks": [published_visual_block],
    "published_facts": [published_visual_fact]
}
fixtures_dir = OUT / "fixtures"
fixtures_dir.mkdir(exist_ok=True)
for name, value in fixtures.items():
    (fixtures_dir / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"schemas": len(S), "paths": len(paths), "operations": sum(len(v) for v in paths.values()), "fixtures": len(fixtures)}, ensure_ascii=False))
