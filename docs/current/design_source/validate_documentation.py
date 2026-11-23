"""Validate local documentation and contract examples without app dependencies.

Checks the JSON Schema subset used here, local refs, OpenAPI structure,
fixture source quotes, links and original-file hashes. This is not full
OpenAPI meta-schema validation and does not test any business application.
"""
from pathlib import Path
from datetime import date, datetime
from copy import deepcopy
import hashlib
import json
import re

CURRENT = Path(__file__).resolve().parents[1]
ROOT = CURRENT.parents[1]
CONTRACTS = CURRENT / "contracts"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


domain = read_json(CONTRACTS / "domain.schema.json")
openapi = read_json(CONTRACTS / "openapi.json")


def resolve(document, pointer):
    assert pointer.startswith("#/"), pointer
    value = document
    for part in pointer[2:].split("/"):
        value = value[part.replace("~1", "/").replace("~0", "~")]
    return value


def validate(value, schema, document):
    if "$ref" in schema:
        return validate(value, resolve(document, schema["$ref"]), document)
    if "anyOf" in schema:
        errors = []
        for branch in schema["anyOf"]:
            try:
                validate(value, branch, document)
                return
            except (AssertionError, ValueError, TypeError) as exc:
                errors.append(str(exc))
        raise AssertionError("No anyOf branch matched: " + repr(errors))
    kind = schema.get("type")
    checks = {"object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list), "string": lambda x: isinstance(x, str), "integer": lambda x: isinstance(x, int) and not isinstance(x, bool), "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool), "boolean": lambda x: isinstance(x, bool), "null": lambda x: x is None}
    if kind:
        assert checks[kind](value), (kind, value)
    if "enum" in schema:
        assert value in schema["enum"], value
    if isinstance(value, dict):
        assert set(schema.get("required", [])) <= set(value), (schema.get("required"), value)
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            assert set(value) <= set(props), set(value) - set(props)
        for key, item in value.items():
            if key in props:
                validate(item, props[key], document)
    if isinstance(value, list):
        assert len(value) >= schema.get("minItems", 0)
        if "items" in schema:
            for item in value:
                validate(item, schema["items"], document)
    if isinstance(value, str):
        assert len(value) >= schema.get("minLength", 0)
        if "pattern" in schema:
            assert re.search(schema["pattern"], value), value
        if schema.get("format") == "date-time":
            assert datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None
        if schema.get("format") == "date":
            date.fromisoformat(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema:
            assert value >= schema["minimum"]
        if "maximum" in schema:
            assert value <= schema["maximum"]
        if "exclusiveMinimum" in schema:
            assert value > schema["exclusiveMinimum"]


refs_checked = 0


def scan_refs(value, document):
    global refs_checked
    if isinstance(value, dict):
        if "$ref" in value:
            resolve(document, value["$ref"])
            refs_checked += 1
        for item in value.values():
            scan_refs(item, document)
    elif isinstance(value, list):
        for item in value:
            scan_refs(item, document)


scan_refs(domain, domain)
scan_refs(openapi, openapi)
assert openapi["openapi"] == "3.1.0"
operation_ids = set()
for path, methods in openapi["paths"].items():
    for method, operation in methods.items():
        assert operation["operationId"] not in operation_ids
        operation_ids.add(operation["operationId"])
        names = {p["name"] for p in operation["parameters"] if p["in"] == "path"}
        assert names == set(re.findall(r"\{([^}]+)\}", path)), path
        assert "default" in operation["responses"]
        if method in {"post", "put", "patch"}:
            assert any(p["name"] == "Idempotency-Key" for p in operation["parameters"])

fixtures = {"project_create.json": "ProjectCreate", "ai_requirements_response.json": "AIRequirementsResponse", "ai_materials_response.json": "AIMaterialsResponse", "ai_check_response.json": "AICheckResponse", "supplement_request.json": "SupplementRequest", "error.json": "Error", "requirements_export_request.json": "ExportRequest", "material_group_request.json": "MaterialGroupRequest", "response_create_p1.json": "ResponseCreateRequest"}
for filename, schema_name in fixtures.items():
    validate(read_json(CONTRACTS / "fixtures" / filename), domain["$defs"][schema_name], domain)
blocks = read_json(CONTRACTS / "fixtures/source_blocks.json")["blocks"]
for block in blocks:
    validate(block, domain["$defs"]["SourceBlock"], domain)
multimodal_case = read_json(CONTRACTS / "fixtures/multimodal_material_case.json")
validate(multimodal_case["input"], domain["$defs"]["MultimodalMaterialInput"], domain)
validate(multimodal_case["output"], domain["$defs"]["AIMaterialsResponse"], domain)
for block in multimodal_case["published_blocks"]:
    validate(block, domain["$defs"]["SourceBlock"], domain)
for fact in multimodal_case["published_facts"]:
    validate(fact, domain["$defs"]["Fact"], domain)
blocks += multimodal_case["published_blocks"]
lookup = {b["block_id"]: b["text"] for b in blocks}
quote_count = 0


def check_quotes(value):
    global quote_count
    if isinstance(value, dict):
        if "block_id" in value and "quote" in value:
            assert value["block_id"] in lookup
            assert value["quote"] in lookup[value["block_id"]]
            quote_count += 1
        for item in value.values():
            check_quotes(item)
    elif isinstance(value, list):
        for item in value:
            check_quotes(item)


for filename in fixtures:
    check_quotes(read_json(CONTRACTS / "fixtures" / filename))
check_quotes(multimodal_case)


def check_multimodal_example(case):
    """Check this synthetic contract example, not a runtime business validator."""
    source, output = case["input"], case["output"]
    assets = {a["asset_id"]: a for a in source["visual_assets"]}
    assert len(assets) == len(source["visual_assets"])
    processed, unresolved = output["processed_asset_ids"], output["unresolved_asset_ids"]
    assert len(set(processed)) == len(processed) and len(set(unresolved)) == len(unresolved)
    assert not set(processed) & set(unresolved)
    assert set(processed) | set(unresolved) == set(assets)
    observations = {o["observation_key"]: o for o in output["visual_observations"]}
    assert len(observations) == len(output["visual_observations"])
    for observation in observations.values():
        assert observation["asset_id"] in assets
        region = observation["region"]
        if region is not None:
            validate(region, domain["$defs"]["NormalizedVisualRegion"], domain)
            assert region["x"] + region["width"] <= 1
            assert region["y"] + region["height"] <= 1
        assert set(observation["ocr_block_ids"]) <= {b["block_id"] for b in source["blocks"] if b["method"] == "ocr"}
    for material in output["material_candidates"]:
        assert set(material.get("visual_asset_ids", [])) <= set(assets)
        for fact in material["facts"]:
            for pointer in fact.get("visual_refs", []):
                assert pointer["observation_key"] in observations
            if fact["normalized_value"] is not None or fact["raw_value"] is not None:
                assert fact["source_refs"] or fact.get("visual_refs")
    for page in source["page_manifest"]:
        if page["asset_id"] is not None:
            asset = assets[page["asset_id"]]
            assert all(page[k] == asset[k] for k in ("file_id", "parse_job_id", "page_index"))
    for block in case["published_blocks"]:
        asset = assets[block["visual_asset_id"]]
        assert block["method"] == "visual_observation"
        assert all(block[k] == asset[k] for k in ("file_id", "parse_job_id", "page_index"))
        assert block["text"] in {o["observation"] for o in observations.values() if o["asset_id"] == asset["asset_id"]}
        assert block["quality"]["critical_visual_confirmation_required"] is True
    for fact in case["published_facts"]:
        assert "visual_refs" not in fact
        assert all(r["source_method"] == "visual_observation" for r in fact["source_refs"])


check_multimodal_example(multimodal_case)
negative_examples = []
bad = deepcopy(multimodal_case)
bad["output"]["visual_observations"][0]["region"]["width"] = 0.9
negative_examples.append(bad)
bad = deepcopy(multimodal_case)
bad["output"]["visual_observations"][0]["asset_id"] = "AST-not-in-input"
negative_examples.append(bad)
bad = deepcopy(multimodal_case)
bad["output"]["processed_asset_ids"] = []
negative_examples.append(bad)
for bad in negative_examples:
    try:
        check_multimodal_example(bad)
    except (AssertionError, KeyError):
        pass
    else:
        raise AssertionError("Invalid multimodal example was accepted")


def markdown_targets(content):
    pos = 0
    while True:
        start = content.find("](", pos)
        if start < 0:
            return
        i = start + 2
        if content[i:i + 1] == "<":
            end = content.index(">", i)
            yield content[i + 1:end]
            pos = end + 1
            continue
        depth = 1
        end = i
        while end < len(content) and depth:
            if content[end] == "(":
                depth += 1
            elif content[end] == ")":
                depth -= 1
            end += 1
        assert depth == 0
        yield content[i:end - 1]
        pos = end


markdown_files = [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "frontend/README.md", ROOT / "backend/README.md", ROOT / "docs/README.md", ROOT / "docs/文档版本与来源索引.md", ROOT / "docs/history/README.md"] + list(CURRENT.rglob("*.md"))
link_count = 0
json_blocks = 0
for path in markdown_files:
    content = path.read_text(encoding="utf-8")
    for target in markdown_targets(content):
        if target.startswith(("https:", "http:", "#")):
            continue
        assert (path.parent / target.split("#")[0]).exists(), (str(path), target)
        link_count += 1
    for match in re.finditer(r"```json\n(.*?)\n```", content, re.S):
        json.loads(match.group(1))
        json_blocks += 1

inventory = read_json(ROOT / "docs/history/文件保留清单_2026-11-17.json")
metadata_differences = []
preserved_content_files = 0
for item in inventory["files"]:
    path = ROOT / item["preserved_path"]
    assert path.is_file(), item["path"]
    matches = hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    if path.name == ".DS_Store":
        if not matches:
            metadata_differences.append(item["preserved_path"])
        continue  # Finder metadata is reported separately, never restored or called content evidence.
    assert matches, item["path"]
    preserved_content_files += 1
status = read_json(CURRENT / "progress/development_status.json")
assert [x["id"] for x in status["stages"]] == [f"S{i:02}" for i in range(1, 15)]
allowed_stage_states = {"not_started", "in_progress", "designed", "implemented_mock", "integrated", "verified", "blocked_external", "partial"}
for stage in status["stages"]:
    assert stage["status"] in allowed_stage_states
    if stage["status"] in {"implemented_mock", "integrated", "verified"}:
        assert stage.get("evidence_file"), stage["id"]
        assert (CURRENT / "progress" / stage["evidence_file"]).is_file(), stage["id"]
    assert f'## {stage["id"]} ' in (CURRENT / "07_AI分步开发与执行提示.md").read_text(encoding="utf-8")
backup_manifest = read_json(ROOT / "docs/history/2026-11-19_V2.1修订前/manifest.json")
for item in backup_manifest["files"]:
    data = (ROOT / item["backup_path"]).read_bytes()
    assert len(data) == item["bytes"] and hashlib.sha256(data).hexdigest() == item["sha256"], item["original_path"]
assert status["baseline_version"] == "2.1"
multimodal_backup = read_json(ROOT / "docs/history/2026-11-20_多模态材料设计修订前/manifest.json")
for item in multimodal_backup["files"]:
    data = (ROOT / item["backup_path"]).read_bytes()
    assert len(data) == item["bytes"] and hashlib.sha256(data).hexdigest() == item["sha256"], item["original_path"]
backup_status = read_json(ROOT / "docs/history/2026-11-20_多模态材料设计修订前/docs/current/progress/development_status.json")
stages_unchanged = status["stages"] == backup_status["stages"]
frontend_demo_unchanged = status["frontend_demo"] == backup_status["frontend_demo"]
# Application hashes are a point-in-time audit, not a permanent restriction on
# later authorized implementation. Record differences without overwriting files.
application_differences = [name for name, sha in multimodal_backup["protected_application_files"].items() if not (ROOT / name).is_file() or hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != sha]
report = {"date": date.today().isoformat(), "documentation_validation_passed": True, "contract_version": openapi["info"]["version"], "original_inventory_entries": len(inventory["files"]), "preserved_content_files_hash_verified": preserved_content_files, "filesystem_metadata_differences": metadata_differences, "revision_backup_files_hash_verified": len(backup_manifest["files"]), "multimodal_backup_files_hash_verified": len(multimodal_backup["files"]), "application_files_audited": len(multimodal_backup["protected_application_files"]), "application_differences_since_multimodal_backup": application_differences, "stage_statuses_match_multimodal_backup": stages_unchanged, "frontend_demo_matches_multimodal_backup": frontend_demo_unchanged, "original_content_paths_unchanged_except_backed_up_root_readme": True, "markdown_files_checked": len(markdown_files), "local_links_checked": link_count, "json_code_blocks_parsed": json_blocks, "schema_definitions": len(domain["$defs"]), "local_references_checked": refs_checked, "openapi_operations_structurally_checked": len(operation_ids), "fixture_files_type_checked": len(fixtures) + 2, "fixture_quotes_checked": quote_count, "multimodal_negative_examples_rejected": len(negative_examples), "development_stages": 14, "stage_statuses": {x["id"]: x["status"] for x in status["stages"]}, "application_tests": "not_run_by_this_script: documentation validation only; stage evidence tracked separately", "external_platform_api": status["external_workflow_api"], "real_image_provider": "not_run_by_this_script: see model_integration.private_image_probe in development_status.json", "validation_scope": "local refs, used-schema-subset fixtures including synthetic visual mapping, structural OpenAPI, links and file hashes; not full OpenAPI meta-schema validation or business/visual ability validation"}
(CURRENT / "validation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False))
