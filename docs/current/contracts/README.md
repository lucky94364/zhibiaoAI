# 当前设计契约

业务基线 V2.1；机器契约 2.1.1，2026-11-20 多模态增补。目标设计领先于实现；S01/S02 基础已验证，业务阶段仍未启动。

- `domain.schema.json`：JSON Schema 2020-12，API 与 AI 数据类型。
- `openapi.json`：OpenAPI 3.1 设计，业务地址 /api/v1；不是集团平台接口，也不是已运行服务。
- `fixtures/`：小型合成内存契约示例，只用于类型、字段和引用校验。负责人示例仅展示有效期单条件，不代表完整 Q02 要求。

真实文件处理测试使用 [既有模拟样本](../../group_platform_materials_v1/samples/manifest.json)。不能用内存 fixture 代替实际 PDF、OCR 或真实模型验收。

生成脚本：`../design_source/build_contracts.py`，不依赖应用；类型/引用及链接检查脚本另见同目录 validate_documentation.py。

本契约约束结构和枚举；来源归属、当前版本、逻辑键完整性、replace 必须目标等跨字段约束还要按数据与状态文档实现服务端校验。

## V2.1 修订范围和实现边界

- P0：RequirementCandidate 的 requirement_domain、handling_type、proof_forms；材料类别/多标签、归组/分类请求；CheckView.action_state；requirements_list 导出。
- P1：annotated_tender 导出、ResponseCreateRequest/ResponseRecord/ResponseEvidenceRef 及 responses 路由。OpenAPI 对响应路由标 x-priority=P1；导出枚举是目标集，以 capabilities.export_kinds 决定实际开放。
- EvidenceRef 保留原文件材料引用结构（可选 kind=material）；P1 增加 kind=response_record 的分支。**P0 服务端必须拒绝该 P1 分支**，不是 schema 能解析就允许核验支持。
- 已实现 Project/Context/Job 的必填结构保持兼容；Scope 新增可选字段，S06 再同步运行时类型。V2.1 新要求/材料必填项用于尚未实现的阶段，旧历史数据迁移为 unknown/空标签等并重新确认，不静默猜分类。
- 追加迁移与快照/导出约束见 02 第 10 节，阶段归属见 07。本次不改应用模型/迁移，不把 schema 生成当成功能完成。

新 fixtures 均为合成结构示例：requirements_export_request（无需核验的要求清单请求）、material_group_request（人工归组请求）、response_create_p1（未来用户声明请求）。它们不证明实际文件分组、签章或模型效果。

## 2.1.1 多模态增补

- 新增 MultimodalMaterialInput、VisualAsset、MaterialPageManifest、VisualObservationCandidate 等内部类型；清单不是图像内容，实际交付由 VisualAssetResolver 和经探针验证的 provider 协议完成，不代表集团平台兼容任何既定协议。
- FactCandidate.visual_refs 是对象数组（每项 observation_key），只在本响应关联观察。后端验证 asset、版本、区域和唯一键后生成 method=visual_observation 的正式源块，再落成 Fact.source_refs；正式 Fact 不含临时键。source_method 由后端派生，视觉描述不是 OCR 逐字摘录。
- AIMaterialsResponse 的 visual_observations、processed_asset_ids、unresolved_asset_ids 为必填数组；两份资产去向须互斥、完整覆盖本次输入，含未处理/超限页。区域为归一化左上坐标，null 仅整页定位，服务端另验区域边界和变换。
- FileDetail.visual_assets/page_manifest、Capabilities.material_multimodal 为可选新增字段；Project/Context/Job 的既有必填结构保持兼容。P0 不新增视觉资产表或 HTTP 路由，来源/任务 JSON 扩展和必要追加迁移在对应开发阶段落实。
- `ai_materials_response.json` 仍是文字引用的类型兼容示例，其视觉数组为空，不能证明新 WF02 完成。`multimodal_material_case.json` 展示“假定 OCR 空”的合成输入、候选视觉引用和后端映射；**无实际图片、无真实调用**，零值 hash 不可用于真实 provider。关键视觉事实未核实、主体未知，不能据此支持资格。

文档校验增加该合成示例及三类非法引用/区域/漏资产反例；这些检查不是运行时业务实现，也不验证视觉语义。实际图像交付、分类和反例必须按 07/08 在 S12/S13 单独验收。


## 实现增补：核验清单只读投影（2026-12-05）

- 运行时新增 `GET /projects/{project_id}/checklist`，返回 `ChecklistProjection`。这是对当前已发布要求的只读投影，不是新的要求版本，也没有 checklist 表；不改变要求、确认或核验状态。
- 投影 profile 采用已确认的 18 项骨架：资格 13（9 项通用 + 4 项项目特定资格）+ 商务 5；技术评审不进入清单，原条款仍保留在 `GET /requirements`。`status` 区分 `needs_review / missing / not_applicable`；项目明确写“无特定资格要求”时，项目特定模板项为 `not_applicable` 并引用该“无”原文，不能伪造为缺失要求。
- `domain.schema.json` 增补 `ChecklistSourceRef/Score/Item/Group/Excluded/Summary/Scope/Projection`；`openapi.json` 增补该操作及响应组件。来源页字段由当前解析块只读回填：`page_index` 为引用权威，`printed_page_label` 只显示，缺失不猜测。
- 该接口是已实现扩展，不表示 18 项模板适用于所有项目、不表示评分总分、也不表示旧 S04.1 样本的页码缺口已解决。

## 实现增补：WF02 材料包、逐字段确认与页级画像（2026-12-05）

- `MaterialExtractionRequest.package` 允许人工声明一个材料包边界（标题、same_document/evidence_set 提示）。它只影响提示词和一次完整 WF02 调用，不创建组、不代替成员确认；组仍由人工通过既有 `material-groups` 端点发布。
- `MaterialExtractionRequest.group_by_folder`（默认 `false`）把上传时的直接父文件夹作为默认候选边界：同一文件夹的文件进入一次 WF02 调用，根目录文件各自独立。显式 `package` 优先于文件夹提示。文件夹不是事实，AI 仍可按实际文档边界拆成多个候选；结果通过 `provenance.package_origin=folder`、`provenance.folder` 记录来源，仍不自动创建组。旧客户端不传该字段，行为不变。
- 新增 `POST /materials/{material_id}/confirmations`（`ConfirmationRequest`）。逐字段确认会追加 `manual_correction` 源块和新事实 ID，保留原 AI 观察；只有全部字段有人工来源、覆盖完整、真实调用且疑问已处理时才转为 `usable`，模拟调用永远不满足。该操作递增版本并清空核验指针，不改变既有核验结论。
- 新增只读 `GET /projects/{project_id}/material-profile`（`MaterialPageProfile`）。页码、缺页、疑似水印字样、分组和重复均为提示：页码用作显示，物理页仍是引用权威；水印字样不进入事实；`group_candidates` 只按显式文档编号或完整页码序列给出跨文件提示，`duplicate_candidates` 不删除材料、不自动归组；`quality_summary` 汇总低文字/缺图/疑似水印页数。真实模型仍必须读取原图，文本水印检测不能替代视觉判断。
- WF02 输出新增 `coverage.quality_fragment_block_ids`：仅把“OCR、≤8 字符拉丁/符号短文本、置信度<50、bbox 触及页面外缘 8%”的块标为质量碎片。碎片仍保留在 `unclassified_block_ids`，不删除、不归入候选、不生成事实；只有这种显式质量碎片不单独阻止首次发布，且材料至少为 `needs_review`。`coverage.all_blocks_classified` 另行记录是否所有块都已分类；其他未分类块仍使 `coverage.complete=false`。这不是通用 OCR 清洗，也不把低置信边缘文字变成可用证据。
- WF02 的 `material_candidate.description` 是文件级说明，可综合图像/OCR/原生文字，不要求逐字引用，也不作为 pass/fail 证据；`FactCandidate` 仅在 `extraction_state=clear` 且非空时强制来源，`unclear/conflicting` 可为空来源但只能待复核。WF03 的明确 pass/fail 仍必须有可回到材料 fact/block 的证据。
- WF02 模型对同一 `field_key` 重复输出多条事实时，服务端保留全部内容并把该组统一标为 `conflicting`、追加复核问题，材料仍为 `needs_review`；不会静默选一条作为 clear 证据。无害的重复 `source_block_ids/labels/visual_asset_ids/unclassified_block_ids` 去重；`observation_key` 仍要求唯一。该规则用于吸收长结构化输出的格式抖动，不改变清晰事实的来源要求。
- WF02 将图像作为主证据、OCR 作为辅助定位：材料事实已有通过校验的 `visual_refs` 时，无法逐字核验的真实块引用会被丢弃并保留问题，不冒充 OCR 原文；不存在的 block_id 或没有视觉依据的事实仍失败。图片已交付且 OCR 置信度<65 的未归属块可保留为 `coverage.low_quality_ocr_context_block_ids`（仍是 `unclassified_block_ids`，不删除/不归组/不生成事实），此时 `coverage.complete` 可继续但 `all_blocks_classified=false`，材料为 `needs_review`；高置信 OCR/原生文字未归属仍阻止发布。
- 材料类别扩展 `award_notice`、`id_card`；材料成员角色扩展合同/验收/发票/公告/证书/查询等受控值。它们是分类和人工关系标签，不是证明真伪或核验通过。
- `ChecklistItem.verification` 是 WF03 当前矩阵的只读聚合，不写入新结论；未运行、过期或待复核的核验不会显示为支持。`ChecklistSummary` 相应增加各状态计数。
- 信用查询字段增加 `subject_match/query_item_code/website_code/query_time_visible/query_result_code/query_result_text`。空白、验证码/登录阻断、主体裁切和未加载不得解释为“无记录”；查询日期未显示时保留疑问，不补造。
