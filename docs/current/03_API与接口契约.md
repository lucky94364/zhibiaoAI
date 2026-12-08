# API 与接口契约

机器可读文件：`contracts/openapi.json`；数据结构：`contracts/domain.schema.json`。业务基线 V2.1，机器契约 2.1.1（2026-11-20 多模态增补），非集团私有模型 API，也非当前服务能力清单。已实现只按 progress 与运行时 OpenAPI 判断；新增接口不得由前端假装可用。

## 1. 公共约定

- 基址 `/api/v1`。JSON 字段使用 snake_case；ID 为字符串；时间有偏移。
- 列表返回 items/total；首版先返回试点规模全部结果，不预造复杂分页。
- 长任务 202 返回 job_id、state、snapshot_id；前端轮询 GET /jobs/{id}。
- 创建资源 201，读取/确认 200；409 版本冲突，422 输入错误，503 依赖不可用。
- 修改请求使用 Idempotency-Key。相同键同体返回原操作；同键异体 409。
- 本机试验的 X-Actor-Id 是操作标签，用于记录，不是生产认证；真实身份集成后替换来源。
- 前端不提交数据库行或存储路径任意更新，只调用固定业务操作。

## 2. 路由总表

| 方法与路径（省略基址） | 行为 | 阶段 |
|---|---|---|
| GET /health | 应用存活 | S01 |
| GET /capabilities | AI、OCR、转换、存储是否配置及真实可用 | S01/S04/S05 |
| GET/POST /projects | 项目列表/创建 | S02 |
| GET/PATCH /projects/{project_id} | 读取/更新上下文；更新触发失效 | S02/S09 |
| POST /projects/{project_id}/files | 单文件 multipart，附 source_kind、relative_path | S03 |
| GET /projects/{project_id}/files | 文件、目录及状态列表 | S03 |
| GET /files/{file_id} | 文件详情及页面/来源信息 | S03/S04 |
| GET /files/{file_id}/content | 下载授权范围内原件 | S03 |
| GET /files/{file_id}/pages/{page_index} | 页面图；未就绪返回明确错误 | S04 |
| POST /files/{file_id}/parse | 创建解析任务 | S04 |
| GET /jobs/{job_id} | 进度、输出、失败及历史状态 | S02 |
| POST /jobs/{job_id}/retry | 创建带 parent_job_id 的重试，不重复副作用 | S04/S09 |
| POST /projects/{project_id}/requirement-extractions | 选定文件/范围提取要求 | S06 |
| GET /projects/{project_id}/requirements | 当前要求及确认情况 | S06 |
| PUT /requirements/{requirement_id} | expected_revision 修订，创建新版本 | S06 |
| POST /projects/{project_id}/material-extractions | 当前解析产物分类与字段提取 | S07 |
| POST /projects/{project_id}/material-extractions/{job_id}/folders/{folder_index}/retry | 只重试部分发布任务中失败的上传文件夹 | S07 |
| GET /projects/{project_id}/materials | 当前材料；可选 include_history | S07 |
| POST /materials/{material_id}/corrections | 人工核对原页后修订字段，发布新材料产物 | S07/S09 |
| POST /materials/{material_id}/classification | 修订主类别/受控多标签，版本检查后发布新材料 | S07 |
| POST /projects/{project_id}/material-groups | 人工确认同文档/项目证据组/重复视图，创建复合材料 | S07 |
| POST /projects/{project_id}/verifications | 对选定要求创建核验运行 | S08/S09 |
| GET /projects/{project_id}/checks | 服务端组装的当前结果矩阵 | S08/S09 |
| POST /projects/{project_id}/reviews | 确认确切要求版本或当前核验结果 | S06/S08 |
| GET /projects/{project_id}/requirement-board | 材料核验/投标注意事项两类只读投影 | S11 |
| POST /projects/{project_id}/requirement-board/export | 按当前投影导出 Excel 快照，可含待复核 | S11 |
| POST /projects/{project_id}/reviews/batch | 整行材料项/注意事项关联要求批量确认 | S11 |
| POST /projects/{project_id}/supplements | 上传新文件引用＋add/replace，完整补材操作 | S09 |
| GET /supplements/{operation_id} | 补材提交和重检状态 | S09 |
| POST /projects/{project_id}/exports | 设计：requirements_list、report、reviewed_bundle；annotated_tender 为 P1；本次未实现 | S11 设计 |
| GET /exports/{export_id} | 设计：导出状态、范围和下载信息；本次未实现 | S11 设计 |
| GET /exports/{export_id}/content | 设计：下载导出文件；本次未实现 | S11 设计 |
| POST /projects/{project_id}/decision | 设计：用户明确放弃/归档，保留原因；本次未实现 | S11 设计 |
| GET/POST /projects/{project_id}/responses | 简单商务响应版本记录；P1，P0 不开放 | S08/S10 后增强 |

上传与补材分开：先上传 pending 新文件，supplements 传这些 file_id 及替换目标。普通首轮文件由解析/提取产物达到可发布状态后进入当前集合；pending 上传不直接污染核验快照。可用性结合图像/文字覆盖与未解决项判断（见 02/04），不以 OCR 是否非空作单一门槛，也不抹除原解析失败。

VerifyRequest.requirement_ids 定义整次报告范围；可选 recheck_requirement_ids 是其中需要重新计算的子集，不填时全算。服务端必须扩大遗漏的受影响项。补材内部继承最近核验范围；用户新增范围时明确重新选择，报告不扩大宣称。

字段修订使用 MaterialCorrectionRequest，fact_id 和 source_block_id 必须属于当前材料。用户对照原页填写 transcription_text、规范值及理由；后端创建 method=manual_correction 的新来源块和新材料产物，记录操作人，旧 OCR 与字段不改。返回新材料，相关结果失效并进入重检；人工誊写的来源在界面显式标记。

视觉观察的人工核实也用本接口：source_block_id 可指当前材料的视觉来源块，transcription_text 明确为人工观察/誊写；发布新来源和材料再重检，不用 reviews 将未知结论直接确认成支持。

### 多模态内部契约（2026-11-20）

MultimodalMaterialInput/VisualAsset/MaterialPageManifest 是后端与 AIWorkflowPort 的内部输入类型，不是集团平台已确认协议，也不是客户端可传任意路径/URL 的新接口。原件、页面资产由业务后端选择，适配器取得实际图像并发送。POST material-extractions 仍只接文件 ID、范围和输入版本，调用者不能提交模型观察假充事实。

GET FileDetail 增加可选 visual_assets/page_manifest；现有原件/页面下载 API 沿用，存储路径和临时图像访问令牌不进入响应或日志。Capabilities 增加可选 model_api（模型 API 真实联通状态）与 material_multimodal，表示实际图片输入与模型理解能力；历史 health/项目接口必填结构保持兼容。workflow_api 作为历史兼容字段保持 unavailable；S05 客户端已实现但未真实探测，model_api/material_multimodal 仍 unavailable，由 S12 验证。

AIMaterialsResponse 增加 visual_observations、processed_asset_ids、unresolved_asset_ids；FactCandidate 增加临时 visual_refs，MaterialCandidate 可附 visual_asset_ids。后端注册正式 visual_observation 来源块后映射到 Fact.source_refs；来源方法可由 SourceRef.source_method 指示。文字 quote 仍须来自原文，视觉 quote 只是观察表述。正式 Fact 不能包含未解析的 observation_key。

视觉区域使用归一化左上坐标，缺区域只定位整页；区域/资产归属检查不代表视觉语义正确。错误增加 AI_IMAGE_INPUT_UNAVAILABLE、VISUAL_REFERENCE_INVALID、AI_INPUT_LIMIT；缺能力、越界/错版视觉引用、超限分别显式失败，不以纯 OCR/截断输入伪装完整多模态执行。

发布的视觉 SourceBlock 用 quality.region 保留资产坐标下的观察区域，并记录 quality.visual_asset_id/producer_job_id；顶层 visual_asset_id 由后端派生。bbox 不用于猜测 OCR 字符框，前端按实际来源方法选择定位方式。

### V2.1 新接口行为

- MaterialClassificationRequest：expected_input_revision、material_type、labels、reason。标签不能改写原文事实，发布新材料后重算候选和关联组；旧结果失效。
- MaterialGroupRequest：expected_input_revision、title、material_type、member_material_ids、relation_kind、canonical_member_id、reason。同文档/证据集保留成员角色；重复视图必须指明 canonical_member_id 且属于成员。验证成员当前性/项目、禁止循环，返回新 Material。已有正式 ID 由用户选择，不由模型创造；提议关系尚不能作为已确认核验依据。人工组 extraction_job_id 可空，以 provenance 记录操作者/时间/理由，不伪造 AI 任务。
- GET checks 的 CheckView 增加 action_state/action_reason。暂无材料响应的条目 result=null、awaiting_response；未来履约 result=null、future_reminder；未知适用性 awaiting_clarification。binding_kind=action_only、validity=current 表示本轮完成了待办分类，不是假装任务 pending，更不代表 supported；没有结果不允许 check 复核。与 validity/review_state/check_state 分列。
- ExportRequest.kind=requirements_list 时无核验任务也可受理；标注 PDF P1 同理。report/reviewed_bundle 要冻结有效核验绑定。下载仍统一 ZIP，包内格式按 02；返回 source_bindings、warnings 说明来源版本和降级定位。
- 响应 P1 使用 ResponseCreateRequest；再次提交同一要求需 expected_response_revision，保存新 revision。只有明确录入不等于签章文件；作者/时间由后端赋值，未来核验引用 ResponseEvidenceRef 并核对原文。P0 不调用该路由。

P0 capabilities 增加可选 export_kinds，按实际已实现能力返回；P1 标注/响应未实现时不开放相关交互，不能因设计 OpenAPI 存在路由就宣称支持。

## 3. 示例请求

```json
{
  "name": "材料核验模拟项目",
  "context": {
    "bidder_name": "青禾数智测试有限公司",
    "project_leader": "林明",
    "deadline": "2026-11-30T09:00:00+08:00",
    "timezone": "Asia/Shanghai"
  },
  "scope": {"label": "模拟Q01-Q04", "source_clause_labels": ["Q01", "Q02", "Q03", "Q04"]}
}
```

新增/替换提交：

```json
{
  "operation": "replace",
  "new_file_ids": ["DOC-new"],
  "target_file_id": "DOC-old",
  "expected_input_revision": 3,
  "reason": "补充有效期覆盖截止日的证书"
}
```

接口不接受客户端直接声称 check_state=supported。模型结果必须经后端校验，人工意见通过 review 追加。

## 4. 错误结构

```json
{
  "error": {
    "code": "VERSION_CONFLICT",
    "message": "材料版本已变化，请刷新后重试",
    "retryable": false,
    "details": {"expected": 3, "current": 4}
  },
  "request_id": "request-example"
}
```

错误码至少包含：VERSION_CONFLICT、IDEMPOTENCY_CONFLICT、FILE_UNSUPPORTED、FILE_PARSE_FAILED、OCR_UNAVAILABLE、CONVERTER_UNAVAILABLE、SOURCE_REFERENCE_INVALID、REQUIREMENT_UNCONFIRMED、INPUT_NOT_READY、AI_NOT_CONFIGURED、AI_OUTPUT_INVALID、EXPORT_NOT_READY、RESOURCE_NOT_FOUND。增加 MATERIAL_RELATION_INVALID、ANNOTATION_LOCATION_UNAVAILABLE、FEATURE_NOT_AVAILABLE；处理关系无效、P1 定位不足或功能未开放。

401/403 留给实际身份系统接入；不能用未知外部 API 的错误格式替代本系统错误。

## 5. 契约维护

按阶段编写 Pydantic 类型并由应用生成运行时 OpenAPI；把路径、字段和枚举与设计对照。目标契约领先于实现是正常的，缺失项记录为 designed；不得一次生成空实现把全部路径注册为“完成”。新增分类/关系字段的迁移归属见 02，阶段任务见 07。S02 已实现的 Project/Context/Job 必填结构保持兼容，Scope 新字段需到 S06 同步实现。

本目录 OpenAPI 不包含集团平台 URL、模型协议或密钥。实际工作流接口必须由已验证示例实现适配。

## S06 已实现子集（2026-11-23）

以下路径均相对 `/api/v1`，写入沿用 Idempotency-Key 和 X-Actor-Id：

- POST `/projects/{id}/requirement-extractions`：file_ids（非空、唯一、同项目当前 tender）、expected_input_revision、可选完整 scope，202 返回持久任务。scope=null 非法；省略则取项目范围。
- GET `/projects/{id}/requirements`：默认当前批次的最新 revision；`include_history=true` 包含旧批次和旧 revision。新增可选 extraction 元数据：extraction_job_id、provider/is_simulated、scope、coverage、questions、snapshot_hash。空值表示尚无已发布清单。兼容性扩展保留契约 2.1.1。
- PUT `/requirements/{id}`：expected_revision、完整 candidate；创建新 revision，旧确认保留且过期。
- POST `/projects/{id}/reviews`：仅 target_kind=requirement，携带当前 target_revision/expected_input_revision；check 复核暂返回 FEATURE_NOT_AVAILABLE。confirm/request_changes 仅影响确认状态。

Scope 对齐 requirement_domains 和 selection_mode。labels/chapters 作为模型范围提示，不据此删减来源；遍历所选招标文件全部当前块。已明确超出领域的候选记入任务 out_of_scope_candidates，unknown 保留，不能靠文件名/标签当证明。coverage 同时保留输入/已处理/未解决块及解析缺口；结构覆盖完整不证明语义提取完整。全部不可读/未解决时任务失败且保留旧清单。未实现要求导出、前端接线、材料提取或正式核验。

## S11 本次实现子集（2026-12-07）

以下路径均相对 `/api/v1`：

- GET `/projects/{id}/requirement-board`：只读投影，返回 `material_items`（固定目录命中项）和 `attention_items`（未命中目录的其余已发布要求），附带目录版本、复核/核验聚合摘要。没有命中项时不生成模板缺失行。
- POST `/projects/{id}/requirement-board/export`：请求体 `all_items` 或 `material_keys`/`attention_keys`；返回 `xlsx` 附件，不是 `exports` 表记录，也不跑提取/核验。空选择返回 422 `EXPORT_EMPTY`。
- POST `/projects/{id}/reviews/batch`：`requirement_ids`（1–200，去重）、`expected_input_revision`、`decision`、`note`；一条材料项关联多条要求时一次写入多条 review_records，任一条过期则整批 `VERSION_CONFLICT`，不部分确认；复用 Idempotency-Key。

本次只交付 Excel 快照和两类确认，未实现 `/exports` 任务、`exports` 记录、下载页、ZIP 材料包、JSON/CSV 报告或 decision API。S11 仍为 partial。

## S07 已实现子集（2026-11-23）

以下路径相对 `/api/v1`；写入沿用 Idempotency-Key / X-Actor-Id：

- POST `/projects/{id}/material-extractions`：ExtractionRequest（file_ids、expected_input_revision、可选完整 scope、可选 `package`）；可另传 `group_by_folder=true`，按上传时的直接父文件夹建立默认候选边界，默认 `false`、根目录文件各自独立。显式 `package` 优先；文件夹只影响提示词和 WF02 调用边界，不创建组，AI 仍可按实际文档边界拆成多个候选。只接受同项目当前 material 解析产物。202 返回持久 extract_materials 任务。`group_by_folder` 批次中单个文件夹的校验/调用失败会写入任务 `output.failed_folders` 并继续后续文件夹；`VERSION_CONFLICT` 与 `AI_NOT_CONFIGURED` 仍终止整批。
- POST `/projects/{id}/material-extractions/{job_id}/folders/{folder_index}/retry`：请求体 FolderRetryRequest（expected_input_revision）；只允许父任务为 failed/interrupted 的 extract_materials，且 `output.failed_folders[folder_index]` 存在。服务端解析该记录的文件 ID，按当前输入版本创建只覆盖此文件夹的新任务；若项目已有材料识别任务在 queued/running，或这些文件的 `latest_material_job_id` 已不是父任务（已有更新处理/重试），返回 409 `INPUT_NOT_READY`，避免并发快照冲突和重复提取。调用者不能提交任意文件或借用整批重试。返回 202 JobAccepted，operation_id=`retry_material_folder`。
- GET `/projects/{id}/materials`：当前且来源/成员仍有效的目录；include_history=true 回看旧、未知、未发布产物。current 是目录当前版本，extraction_state=needs_review 仍不能作正式可用证据。
- POST `/materials/{id}/classification`：MaterialClassificationRequest，分类/受控标签不能当事实证明，返回新材料，旧产物及关联组失效。
- POST `/materials/{id}/corrections`：MaterialCorrectionRequest，fact/source 必须属于当前材料，返回新事实及 manual_correction 来源的新材料。
- POST `/projects/{id}/material-groups`：MaterialGroupRequest，人工确认来源关系，模型建议不会自动调用。兼容新增可选 supersedes_material_id，供关系修订；旧组必须当前，禁止引用被替代组或其上级。duplicate_views 必须有组内 canonical，其他关系不接受 canonical。

任务 output 保留 call 的 provider/is_simulated、coverage 的逐页 image_state/ocr_state/model_state、实际交付图像指纹、processed/unresolved 和 unclassified、questions、未确认 group_suggestions，以及 current/unpublished_material_ids。文件夹批次另保留 `requested_file_ids`、`published_file_ids`、`failed_folders`（folder/label/file_count/code/message，诊断 details 仍只在任务详情）；部分成功任务为 failed 且 `error.code=MATERIAL_FOLDERS_PARTIAL`，但仍可能 `published_current=true`。部分发布与技术失败分别记录，不能只看技术任务状态推断材料缺失。来源通过现有文件详情/历史 parse_job_id 与页面 API 定位；visual_observation 与 manual_correction 方法显式区分 OCR。 引用校验失败时 `error.details.attempts` 保留失败尝试的 `path`、`block_id`、`reason`、`block_method`、`block_file_id`、`block_page_index`，便于定位候选/事实/引用；不返回 quote 或原文。

所有人工变动递增 input_revision 并保存 invalidation，核验/局部重检仍未实现。没有开放任意客户端视觉观察上传、结果确认改结论或替换旧文件的旁路。机器契约保持2.1.1，仅增加组修订的可选属性；当前前端原型未接线。


## 2026-11-23 S08 实现增补

S08已实现持久核验任务、完整快照/规则/WF03建议/后置约束、原子矩阵发布及确切check复核。POST verifications要求当前已确认要求，S08仅接受整次范围，局部recheck留S09；GET checks由服务端返回result与action_only、validity、review_state、引用和provenance，输入变化的旧范围保守标stale。原要求提取complete=false与unresolved持续显示，不声明全项目无遗漏。待编制响应/未来履约/待澄清不当作supported或资格失败；确认只改变复核信息。0007_s08追加最新任务指针和不可变结果诊断，不改历史。

真实集团WF03已在原初四项模拟要求/三份needs_review材料上接通，四项全部needs_review，integrated限定子集；不是业务准确率或完整闭环验收。日期/年度/金额只比较明确单位和已知基准，未知字段不猜映射；跨独立证据单位不能拼接同项目all证明，any保留完整替代路径。同名自然语言类型匹配不可靠时保留全目录待复核，不误判missing。详细文件、命令、运行证据、确定性边界测试及限制见docs/current/progress/S08.md。

## 2026-11-24 S09 实现增补

POST supplements 已实现 add/replace：new_file_ids、expected_input_revision、reason 必填，replace 还需一个 target_file_id 且只有一个新文件；add 不接受目标。202 返回 SupplementOperation，新增可选 details 包含子任务、提交版本和影响原因；GET supplements 返回当前状态。新 pending 文件由操作独占解析/提取，未准备完整前不进入有效材料与核验快照。failed 表示未切换；recheck_failed 表示已提交材料但重检未成功；使用当前父 job 的 retry 恢复，不允许所属子任务独立重试。

VerifyRequest 的 recheck_requirement_ids 现支持 requirement_ids 内的子集；服务端按逐项完整依赖扩大，未知/映射或主体冲突保守重算。报告范围保持完整，未变项必须绑定原结果 hash/快照/确认；重检期间可返回沿用 current 与受影响 stale/pending 并存，不能假报整份更新。替换失效的关系保留历史；暂存、原子提交与真实模型限定验收见 [S09记录](progress/S09.md)。此前S07/S08“未实现补材/局部重检”为当时状态。


## 2026-11-24 S10最新集成状态

S10 已完成真实 API 前端工作台限定集成（integrated），入口 `/projects`；任务恢复、原文页级定位、409、补材失败/重试、真实证书替换及四项重检经过浏览器验收。真实WF01为17/19块、7候选，只有四条完整要求确认后进入本次核验，最终四项均current/needs_review，不表示完整提取或业务准确率。独立mock事务验收与真实调用分开；既有S04/S12/MinerU/711/713限制保留。当前未推进S11或部署，完整业务闭环未完成。详情见[阶段记录](progress/S10.md)及[调用索引](progress/S10_real_runs.json)。本节更新此前S10未启动/仅原型的历史状态。

新增 `GET /api/v1/projects/{project_id}/activity`（最近200条加所有执行中任务/补材操作，不含输入/输出），及 `GET /api/v1/projects/{project_id}/sources/{block_id}`（项目隔离的真实历史来源）。FileRecord增加可空的 current_parse_job_id、latest_material_job_id、supplement_operation_id；既有数据库字段的只读展示，无新迁移。任务摘要含 owner_operation_id，所属补材子任务由父操作恢复。任务摘要另带裁剪后的 `failed_folders`（不含错误 details/原文），用于材料页和处理记录定位单独重试；完整失败信息只在任务详情读取。契约生成源同步更新。
