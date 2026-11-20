# 当前设计契约

V2.1，2026-11-19。目标设计领先于实现；S01/S02 基础已验证，业务阶段仍未启动。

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
