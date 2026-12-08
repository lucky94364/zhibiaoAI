# S07 增补：WF02 材料工作流优化（2026-12-05）

状态：**implemented / integrated 限定子集**。本增补在既有 S07 材料提取上增加人工材料包/上传文件夹默认边界、逐字段看图确认、信用查询结构化字段、只读页级画像、材料成员角色和清单核验聚合。没有把模拟提取提升为真实业务准确率，也没有把水印/缺页/重复提示当作事实或自动删除依据。

## 目标与边界

用户要求先把第二条工作流（材料理解）优化好：材料可能是一份完整文档、同一文档的多个文件/页、证据集或重复视图，图片和 PDF 混放，还可能有水印。处理顺序应为“准备完整上下文 → AI 联合看图与文字 → 结构化事实 → 第三条工作流核验”。本次实现遵守以下边界：

- 人工材料包或上传时的直接父文件夹只提供候选边界，不是事实，也不等于自动归组；AI 返回的组建议仍是 `confirmed=false`，必须人工确认后通过既有材料组接口发布。
- 图像、OCR/原生文字和业务提示词一起送入模型；水印是质量层，不是业务原文或事实来源；水印遮挡导致字段不可读时必须 `unclear/conflicting`，不能猜。
- 空白/未加载/验证码/主体裁切不等于“没有记录”；查询日期未显示时保留疑问，不补造。
- 逐字段确认只追加人工来源和新事实 ID，不覆盖原 AI 观察；只有全部字段有人工来源、覆盖完整、真实调用且疑问已处理才转为 `usable`。模拟调用永远不会因确认而变成可用。
- 页级画像只读；页码用于显示，物理 PDF 页仍是引用权威；缺页/重复/疑似水印只是提示。

## 主要改动

### 1. 材料包与一次完整 WF02

- `backend/app/schemas/materials.py` 新增 `MaterialPackage`（标题、`same_document|evidence_set|duplicate_views` 提示、可选说明）和 `MaterialExtractionRequest.package`。
- `backend/app/services/materials.py` 将包写入冻结快照；`material_file_batches=true` 时，只有材料包强制一次完整调用，避免把同一合同的不同页拆成独立材料。单候选包保留人工标题，provenance 记录 package。
- 前端材料页增加“按一个材料包提取”和材料包标题；包只影响提示和调用边界，不创建材料组。
- 2026-12-07 增补“按文件夹各作为一份材料”：见文末“文件夹默认合并理解”。文件夹只是默认提示，显式材料包优先；AI 仍须按实际文档边界拆分。

### 2. 逐字段看图确认

- 新增 `POST /materials/{material_id}/confirmations`（`ConfirmationRequest`，`FieldConfirmation`）。
- 每个被确认字段追加 `manual_correction` source block（原文、来源图像、区域、变换、操作者、理由、`human_verified=true`），追加新事实 ID；原事实/OCR/视觉观察保留在 provenance。
- 晋升门 `_confirmed_usable` 检查：非模拟调用、coverage.complete、有事实、无疑问、类别不是 unknown、全部事实 clear、每个事实至少一个 `human_verified` 来源。任一不满足继续 `needs_review`。
- 前端抽屉提供“逐字段看图确认”，可勾选字段、核对原文和规范值、填写理由；确认后版本递增、核验指针清空，既有核验结论不沿用。

### 3. 信用查询结构化

- 字段扩展为 `query_subject/subject_match/query_item/query_item_code/website/website_code/query_time/query_time_visible/query_result/query_result_code/query_result_text`。
- 提示词明确五个维度分别记录；`query_result_code` 区分 `no_records / records_found / blank_not_loaded / subject_cropped / unclear`。
- WF03 `_coverage` 按主体、事项、网站、时间、结果分组检查；只有页面明确“没有找到/无记录”且条件已执行时才允许 `no_records`。空白/主体裁切/未加载/结果不明增加限制“不能按无记录通过”；主体不一致或无法确认也限制。
- 前端信用材料抽屉展示逐字段矩阵，明确“空白/未加载 ≠ 无记录”。

### 4. 只读页级画像与重复提示

- 新增 `GET /projects/{project_id}/material-profile`（`file_ids` 可选），以及材料提取输出 `page_profile`。不调用 AI、不写库、不改变材料。
- 每页统计：物理页、可见文字量、OCR/图像状态、印刷页码/总页数、文档编号提示、可能类别、疑似水印字样（扫描全能王/水印/仅供/样张等）、低文字和缺图问题。
- 页码连续性：识别“第N页/共M页”“N/M”“-N-”和独立页码；有缺口时提示疑似缺页。单页文件显示第N（N>1）时只提示“可能属于跨文件文档”，不直接判缺页，避免把同一合同的不同文件误报为缺页。
- 重复提示：同一资产为确定重复；近似重复必须同时满足 dHash 距离≤4、宽高比接近和字符 bigram 相似度≥0.90，才给出“重复提示”。阈值故意保守，证书模板/回纹底纹不能自动删除；重复视图仍需人工通过既有 `duplicate_views` 组确认。
- 跨文件分组提示：`group_candidates` 只使用显式文档编号（合同/项目/证书号）或“页码 1..N 完整且总页数、文档类型一致”两种确定性信号；重叠页码不合并，所有候选 `confirmed=false`，不自动建组。
- 质量汇总：`quality_summary` 统计总页数、低文字页、缺图页、疑似水印页；`watermark_page_count` 只统计 OCR/原生文字能读到的水印字样。
- 前端“页级画像”卡片展示分组提示、缺页/跨文件提示、重复提示、质量汇总、逐页疑似水印和低文字状态。

### 5. 类别、角色与清单聚合

- 材料类别增加 `award_notice`（中标/成交公告）和 `id_card`（身份证明），字段词表同步；仅为类别扩展，不表示类别已被真实案例验收。
- 材料成员角色增加 `contract/acceptance/invoice/announcement/certificate/query/other`；仍受现有同文档/证据集/重复视图规则、叶子不重叠和主体冲突检查约束。
- `ChecklistItem.verification` 只读聚合当前 WF03 矩阵：全部 current 且 supported → supported；过期 → needs_review；contradicted/partial/missing/needs_review 分别保守呈现；无结果 → not_verified。模板 `not_applicable` 不进入核验。前端清单增加“核验结果”列和逐要求明细，`ChecklistSummary` 增加各状态计数。

## 验收命令与结果

在本工作区实际执行：

```sh
# backend 下
.venv/bin/python -m pytest -q
# 结果：本轮最终全量 249 passed, 1 skipped, 1 warning（89.38s）；新增/相关定向 test_s07.py 55 passed + test_checklist.py 6 passed

# 项目根
cd frontend && npm run typecheck && npm run build
# typecheck 通过；vite build 成功，仅有既有 >500kB chunk 提示

python3 docs/current/design_source/validate_documentation.py
# documentation_validation_passed=true；schema 82、OpenAPI 操作 41、fixtures 11

cd backend && ZB_DATABASE_URL="sqlite:///var/zhb.db" .venv/bin/alembic check
# No new upgrade operations detected.

git diff --check
# 通过
```

专项测试覆盖：模拟调用确认仍 `needs_review`；将测试库 provenance 显式改为非模拟后，逐字段确认转为 `usable` 并可进入 evidence_units；包请求在 `material_file_batches=true` 时只发一次 WF02、每个候选带包标题；页级画像只读、不改变材料列表/版本；清单空矩阵为 `not_verified`、current supported 为 supported、stale 为 needs_review、partial 为 partial。

### data1 真实解析/画像（仅确定性检查，非真实模型准确率）

在独立临时库、`ocr_provider=tesseract`、`chi_sim+eng` 下上传并解析 `data1` 的 47 张图片，47 个 parse 任务全部 succeeded；随后调用只读画像接口。该运行证明：

- 47 份文件/47 个物理页都进入画像；每页图像状态 ready。
- Tesseract 能识别部分印刷页码（如 1、2、4、5、6）；对“单页文件显示第6页”给出跨文件可能提示，对有总页数的文件给出页码缺口提示。
- 首次全量画像曾对证书模板给出 8 条低置信重复提示；随后把文字相似度门槛提高到 0.90 并增加 S07 回归，但没有重新跑全量 data1 重复统计。因此上述 8 条是阈值收紧前的记录，不是最终候选数。
- OCR 未稳定读出“扫描全能王”等水印字样，因此 `watermark_suspected=0` **不能**解释为“没有水印”；水印是否影响由真实视觉模型和人工看原图判断。该限制已写入页面卡片和本记录。
- 该临时库/文件在检查后删除，没有写入默认业务库或用户 data1 目录。

未执行：真实集团模型对 data1 全部 47 页的 WF02 语义准确率验收；真实水印去噪模型；自动删除/自动归组；分组/契约增补后的最终全量回归（只跑了 S07/checklist 和受影响的 S06/foundation 子集）。以上真实模型项均需用户另行授权并用真实模型探针。

## 限制与后续

- 本次没有新增 AI 页级预扫描调用。真实模型仍在主 WF02 中直接看原图；`wf02.txt` 明确要求排除水印/底纹/角标，遮挡字段必须标 unclear/conflicting。文本 OCR 能读出的水印才进入页级画像提示，不能把“未检测到文本水印”当作无水印。
- 近似重复只用图像版式+文字相似度做提示；不自动删除、不自动建组，避免重复证书模板误伤。
- 材料包/文件夹只保证调用边界，不保证模型一定正确分页或拆开混合材料；最终关系仍需人工组确认。
- 逐字段确认的 `accept_questions` 是人工显式承担疑问风险；它不认证签章、网站真实性或第三方记录。
- 清单核验聚合是只读视图，不创建核验记录；没有 WF03 的项目显示未核验，不会显示为支持。
- 新类别/角色尚未用真实业务样本验收；前端浏览器 E2E 未在本轮重复执行。

## 文件

后端：`app/schemas/materials.py`、`app/schemas/requirements.py`、`app/api/materials.py`、`app/services/materials.py`、`app/services/material_profile.py`（新增）、`app/services/material_fields.py`、`app/services/verifications.py`、`app/services/checklist.py`、`app/ai/input.py`、`app/ai/prompts/wf02.txt`。

契约：`docs/current/contracts/domain.schema.json`、`openapi.json`、`docs/current/contracts/README.md`。

前端：`src/api/types.ts`、`src/features/workbench/Materials.tsx`、`Checklist.tsx`、`shared.tsx`。

测试：`backend/tests/test_s07.py`、`test_s06.py`、`test_checklist.py`、`test_foundation.py`。

## 2026-12-05 真实项目 WF02 失败定位与复测（用户案例）

### 现象和日志结论

项目 `PRJ-98462dfb-8c5f-4508-abc5-73022bc6c002`（数字孪生大屏--公开招标文件(1)）上传 47 张材料图片后，单文件 `26.jpg` 的 WF02 任务 `JOB-44c218a3-ae31-4972-ae4d-045a509a4dd3` 失败，错误为 `MATERIAL_EXTRACTION_INCOMPLETE`。这不是解析失败：`26.jpg` 的 parse 任务 `JOB-9679679a-a92a-4d1f-8656-8108a92036dd` 状态为 succeeded，页清单 `image_state=ready`、`ocr_state=succeeded`、正文 899 字，模型调用也是真实 `internal_model / DeepSeek-V4-Flash`（`chatcmpl-aadaf69cc796a57c`）。

失败的直接原因是覆盖门禁：模型把右侧页边一个低置信 OCR 碎片 `BLK-39ac68c7-e9f1-42a2-876e-ca47d3513a60`（文本 `ac. at`，置信度 43.06，bbox `[1360,1454,1384,1531]`，页面 1473×1906）留在 `unclassified_block_ids`。该块没有被伪造为业务事实，但旧规则把任何 `unclassified` 都算作 `coverage.complete=false`，首个有效材料集合因此不发布，候选只以 superseded 暂存，错误显示为“未处理图像或不完整新产物”。

同时发现重试陷阱：失败的提取尝试已经把“未发布”的结果写进 `effect:publish-materials:{publication_key}` 幂等账本；同一 publication key 的重试会回放该失败结果，不重新调用模型，所以用户点“重试”看起来仍然失败。原 26.jpg 的两次重试 `JOB-17a81eb4...` / `JOB-4e318403...` 都带有 `replayed_publication=true`，模型 run id 与原任务相同。

### 本次修正

1. `backend/app/services/materials.py` 增加窄范围 `_edge_noise_block_ids()`：仅 OCR、≤8 字符的拉丁/符号短文本、置信度 <50、bbox 触及页面外缘 8% 的块才归为质量碎片。质量碎片不被删除、不被塞进候选、不被标成 processed；仍保留在 `unclassified_block_ids`，另在 `coverage.quality_fragment_block_ids` 和问题中展示。`coverage.complete` 只忽略这种已显式保留的质量碎片；其余 `unclassified` 仍使任务失败。`coverage.all_blocks_classified` 单独保留“并非所有块都已分类”的事实，质量碎片存在时材料至少是 `needs_review`，不会变成 usable。
2. `backend/app/tasks/store.py` 修正初始失败的重试语义：若项目尚无任何 current 材料、父任务未发布，重试生成新的 publication key，重新执行 WF02；若已有 current 集合，则保持原 key 回放，避免重复追加暂存历史。该规则有 S07 回归覆盖。
3. `backend/tests/test_s07.py` 增加 `_edge_noise_block_ids` 单元测试、一个“质量碎片可发布但保持 needs_review”的端到端测试，以及初始失败重试获得新 key 的测试。

### 实际复测（真实模型、非模拟）

| 运行 | 结果 | 说明 |
|---|---|---|
| `26.jpg` 单独重新发起 `JOB-6d1c639e-715e-4cee-974b-1b67e6539df4` | **succeeded** | `coverage.complete=true`、`all_blocks_classified=true`、`published_current=true`，生成 current 材料 `MAT-6d24cb7b-7f22-4eaa-9da2-60c683b1a296`（performance_contract，needs_review）。本次模型输出恰好没有未分类块，因此质量碎片规则未触发；但任务和字段均已真实落库。 |
| `1.png` 单独 `JOB-5731e785-ecb0-4031-b8ee-95f6ba9e0198` | **succeeded** | `coverage.complete=true`，发布 current 材料。 |
| 47 张一次性 `JOB-fc6b0506-4d0f-4f73-ade8-7984978ed3bc` 第 1 次 | **failed at 1.png** | 3 次模型尝试均为 `AI_OUTPUT_INVALID`（原文引用不存在/超范围/摘录不匹配）；任务未发布，旧 current 保持。 |
| 47 张一次性 `JOB-c2cc12d1-9492-4ccf-822a-e893ec776682` 第 2 次 | **failed at 10.png** | 3 次尝试均为 `AI_OUTPUT_INVALID`（`material_candidates[0].facts[5].source_refs[0]`）；任务未发布。 |
| `10.png` 单独 `JOB-bb6a0832-2dab-425a-a409-dd90ef446d17` | **failed** | 同一引用校验失败；该页是中国执行信息公开网查询截图，OCR 对查询条件/结果行严重错字，模型反复用视觉读出的主体去引用 OCR 块，属于模型引用保真问题，不是解析或发布门禁。 |

### 当时结论边界（旧策略，历史记录）

- `26.jpg` 的具体问题已定位并解决：单文件 WF02 可成功发布，材料为 `needs_review`；没有把低置信页边碎片伪造成字段，也没有绕过来源校验。
- 47 张全量 WF02 **尚未通过**：两轮全量分别卡在 `1.png` 和 `10.png` 的模型原文引用校验。当前系统按“完整文件批次 + 全量成功才替换 current”保守设计，所以不会用不完整结果覆盖已发布材料；这是有意安全行为，不是“材料缺失”。
- 该轮结束时生产项目有 `26.jpg` 和 `1.png` 两个 current 材料；其余 45 张仍是 pending、未发布。全量材料验收需要继续处理模型引用问题或人工逐项复核，不能把该轮结果表述为 47 张全部成功。
- **本节是旧策略的历史结论。** 2026-12-05 追加的“OCR 降为辅助证据”策略已让 `10.png` 单文件在 `JOB-316cde1e-dd42-4803-8fa8-0e8f9c748c06` 成功发布 `MAT-82abbc22-...`；全量批次仍需看下节的最新复测，不能用旧结论替代。
- 由于项目已有 current 材料，旧失败任务的重试会按保护规则回放；要继续尝试其余文件应重新发起材料提取请求，而不是点旧任务重试。

### 本轮执行命令

```sh
# backend 下
.venv/bin/python -m pytest tests/test_s07.py -q
# 当时 51 passed, 1 warning（本次最终 55 passed）
```

- `test_s07.py` 新增 4 项（视觉回退 2 项、低置信 OCR 上下文 2 项）后 55 passed；`git diff --check` 通过。
- 真实模型调用均为当前 `.env` 的 `internal_model / DeepSeek-V4-Flash`，不是 mock；`image_semantics_verified=false` 时材料保持 `needs_review`。
- 本小节对应的旧策略轮次没有重新调用 47 张全量；没有做真实业务准确率验收，没有提交或部署。新策略的全量复测见后文。

## 2026-12-05 追加：OCR 降为辅助证据后的复测

用户指出低质量图片的 OCR 不可靠，多模态模型看图才是主路径，OCR 只应辅助。此前“所有 OCR 引用必须逐字命中”以及“所有 OCR 块必须归类”两个门禁把这种材料挡死。按该反馈调整为“图像为主、OCR 为辅”，但没有放宽到无条件信任模型：

1. **原文引用降级**：材料事实已有有效 `visual_refs`（已校验的页面观察）时，若 `source_refs` 指向真实存在但无法按原文逐字核验的块，丢弃不可核验引用、保留视觉观察，并在候选 `questions` 记录“原文引用无法逐字核验，已改用页面视觉观察……丢弃 N 条不可核验引用”。若 block_id 本身不存在、或没有有效视觉观察，仍按原错误失败，不能凭空伪造来源。
2. **低置信 OCR 上下文**：图片实际交付且页面 `image_state=ready` 时，OCR 置信度 <65 的未归属块保留为 `coverage.low_quality_ocr_context_block_ids`，不删除、不归入候选、不生成事实；`complete` 可继续，但 `all_blocks_classified=false`，材料至少 `needs_review`，问题中展示数量。高置信 OCR 与原生文字未归属仍然阻止发布，避免把可读业务条款悄悄丢掉。
3. WF01 招标条款的严格引用、材料中没有视觉依据的事实、以及伪造块 ID 均不受影响。

### 10.png 实际复测

`JOB-316cde1e-dd42-4803-8fa8-0e8f9c748c06` 在新策略下 **succeeded**：

- `coverage.complete=true`；
- `low_quality_ocr_context_block_ids` 包含 6 个低置信 OCR 块，保留为辅助上下文；
- 发布 `MAT-82abbc22-65dd-4740-9b3d-c360030efc09`（`credit_query`，`needs_review`，current）；
- `query_subject`、`query_result_code` 等来自校验过的视觉观察；OCR 错字（“全屋范转”“江西有三科技”）只在问题中保留，不冒充视觉主体；
- 页面实际文字“江西航旺科技有限公司”和 OCR 的“江西有三科技有限公司”差异保留在问题中，待人工复核。

历史失败记录（`JOB-bb6...` 等）保留，不能用本次成功覆盖；它们证明的是旧策略下的失败，不是新策略的重复实验结果。

### 47 张全量在新策略下的复测

为确认不是只对单文件“放水”，又跑了两次 47 张全量（同一真实项目、`input_revision=5`，worker 已加载本次改动）：

| 任务 | 结果 | 失败点与含义 |
| --- | --- | --- |
| `JOB-44e07b5d-6047-4d31-98bc-6de7156bedc3` | **failed at 10.png** | 3 次尝试分别为：真实块引用无法逐字命中、非空事实 `facts[7]` 无任何 source/visual 来源、以及模型漏报 7 个低置信 OCR 块导致分区不完整。 |
| `JOB-a3359b9f-54a7-4565-8143-780ab42476f9` | **failed at 10.png** | 3 次尝试分别为 `facts[1]`（unclear，0 source/0 visual）、`facts[5].source_refs[0]` 引用失败、`facts[7]`（clear，0 source/0 visual）。 |

这两次说明：**逐字 OCR 引用门禁已不再单独卡住 10.png**（单文件 `JOB-316...` 在同样策略下已成功），但模型仍会在 10.png 输出“有值却完全没有来源”的事实，或漏报低置信块。对于前者没有可核验的视觉指向，若服务器强行补 citation 就是伪造证据；对于后者若悄悄补进候选就是篡改归组。因此全量失败保留为模型输出完整性问题，不是重新打开 OCR 门禁。

当前项目状态：47 份材料中 `26.jpg`、`1.png`、`10.png` 三份为 current，均 `needs_review`；其余 44 份仍 pending。单文件通过数 3，全量 47 仍未通过。

验证：`test_s07.py` 55 passed；全量回归 249 passed, 1 skipped, 1 warning（89.38s）。本轮修改未提交、未部署。


## 2026-12-05 追加：文件说明与来源事实分层（回答“是否必须保留来源事实”）

用户的问题是：材料到原图的可追溯性到底为了什么；既然多模态模型可以看图、OCR 只是辅助，是否还需要逐字段的来源事实，能否让 AI 直接给出文件说明，再用于和标书要求核对。

### 结论

- **文件级“这份材料是什么”的说明不需要逐字段 quote。** 它可以综合原图、OCR、原生文字和字段生成，用于前端阅读、人工判断和后续解释；把它强制绑定到每一个字段的逐字来源，会再次把低质量 OCR 变成阻塞门禁。
- **“符合就自动通过”需要结论级来源。** 这不是为了展示好看，而是为了防止模型把猜测、错字或另一份材料的文字当成“符合”。没有来源时，系统可以给出说明和不符合/待复核原因，但不应自动判 pass；否则一旦误通过，用户看到的只是一个无法复核的结论。
- 因此本轮没有删除全部来源校验，而是把“说明”和“可作证据的事实”拆成两层：**说明可以没有逐字引用；清晰事实必须有来源；unclear/conflicting 事实可以没有来源，但只能待复核；WF03 的 pass/fail 仍必须能回到材料 fact/block。**

### 实现

1. `MaterialCandidate.description`（可选字符串）加入 `docs/current/contracts/domain.schema.json` 和 `openapi.json`；WF02 提示词要求每个候选给出 50–300 字文件说明，明确它只用于说明，不作为 pass/fail 证据。
2. `backend/app/ai/validators.py`：只有 `extraction_state=clear` 且非空的事实缺来源才报“清晰事实缺少来源”；`unclear/conflicting` 可保留空 `source_refs`，但不会被当成清晰事实。
3. `backend/app/services/materials.py`：将说明存入 `material.provenance.description`，不新增数据库列；无来源的 unclear 事实照常发布，材料至少 `needs_review`。
4. `frontend/src/features/workbench/Materials.tsx`：材料表增加“文件说明”列，详情抽屉展示说明；没有说明时明确显示“未生成文件说明”。
5. WF03 提示词明确：`provenance.description` 可帮助理解文件、解释不符合原因，但不能代替 fact/block；没有可引用事实/视觉证据时只能 needs_review。清晰的视觉来源校验、伪造 block_id 的失败关闭、低置信 OCR 辅助上下文策略均未放宽。自动 pass 仍要求 current/usable 材料、clear fact 与可逐字核验或人工确认的视觉来源。

### 真实模型复测

`10.png` 在真实 `internal_model / DeepSeek-V4-Flash` 下重新提取：`JOB-e704fbe7-91e9-44b0-89c1-dc954cbc9adc` **succeeded**，发布 `MAT-7a84d02c-1da3-4bef-af13-88e655bfb3bf`（`credit_query`，`needs_review`）。

- 任务输出 `coverage.complete=true`，5 个低置信 OCR 块保留在 `low_quality_ocr_context_block_ids`；
- 材料的 `provenance.description` 已生成，内容概述“中国执行信息公开网失信被执行人查询页面、查询主体、查询结果和页面栏目内容”，并明确提示 OCR 偏差需人工核对；
- `subject_match`、`query_time` 等 `unclear/absent` 事实允许 0 条来源；`query_subject`、`query_result` 等仍保留来源；查询结果与 OCR 差异继续标为 `conflicting` 并写入问题；
- 材料仍是 `needs_review`：`image_semantics_verified=false`，且存在冲突/疑问，不能因为“有说明”就自动变成 usable 或 pass。

### 边界

- 本轮没有把“自动通过”改成只看说明；如果业务上要求完全无来源也能 pass，那是放宽误通过风险的独立决策，不应由本次说明层改动暗含。
- 47 张全量在本次改动后另起 `JOB-9f9a4dc9-f871-4c96-ab69-86b31f0f6705`，在完成 8/47 时于 `34.png` 失败；3 次尝试均为 `AI_OUTPUT_INVALID`（“重复逻辑键或引用键”），任务未发布，原有 3 个 current 材料保持不变。该失败是模型输出的重复键问题，不是本次说明层放宽造成的来源失败；不能把单文件成功表述为 47 张全量通过。
- 真实模型准确率、业务资格结论均未验收；材料仍为 `needs_review`，前端展示的是说明和待复核原因，不是资格通过结论。

### 47 张全量在本轮后的结果

`JOB-9f9a4dc9-f871-4c96-ab69-86b31f0f6705` 失败于 `34.png`，不是 `10.png`，也不是来源门禁：进度 8/47 时 3 次真实模型尝试均返回重复逻辑键/引用键，服务端按 `AI_OUTPUT_INVALID` 拒绝；没有发布部分结果。当前项目仍是 3 个 current 材料（26.jpg、1.png、10.png），其余 44 张 pending。该结果说明“说明层不需要逐字段来源”并不能消除模型输出完整性问题，也不能据此宣称 47 张全部通过。

### 验证

- `backend/.venv/bin/python -m pytest tests/test_s07.py -q`：**58 passed**（新增 3 项：说明存储、unclear 空来源可发布、clear 空来源仍失败）；
- 全量：**252 passed, 1 skipped, 1 warning**（93.17s）；
- `docs/current/design_source/validate_documentation.py`：passed=true；
- 本地改动未提交、未推送、未部署。

## 2026-12-05 追加：34.png 重复字段定位与竞争版输出减压

### 失败原因

47 张批次在 `34.png` 的 3 次尝试都返回 `AI_OUTPUT_INVALID`，原先只有“重复逻辑键或引用键”。加强 `validators.unique()` 的错误路径后，另起单文件诊断任务 `JOB-86b89f18-5364-41cc-acb2-c5fd2a99bd6b`，3 次尝试均落到同一路径：

```text
material_candidates[0].facts.field_key
```

`34.png` 是合同验收条款页，OCR 约 31 块，模型把多个条款都归到 `contract_subject`，输出了重复字段。不是图片无法识别，也不是说明层或来源门禁失败，而是**长结构化 JSON 的字段一致性错误**。同一文件随后单独重跑可以成功，说明模型具备读图能力，但一次生成不稳定。

### 处理

1. **提示词减压**：`wf02.txt` 明确每个 `field_key` 最多一条 fact；同一字段多个条款合并成一条，其余放 description/questions；事实通常只保留 1–3 条，没有把握可 `facts=[]`；`source_block_ids/labels/visual_asset_ids` 不重复。这样不要求模型为“完整性”制造重复事实。
2. **重复事实不整份失败，但也不静默选一个**：`validators.py` 将同一 `field_key` 的多条事实全部保留，统一标为 `conflicting` 并追加复核问题。材料至少 `needs_review`，WF03 不能拿其中一条当作 clear 证据通过。这样既避免 34.png 再次拖垮整批，也不让服务器替模型猜哪条值是真的。
3. **无害重复列表直接去重**：`source_block_ids`、`labels`、`visual_asset_ids`、`unclassified_block_ids`、归组成员 ID 重复时保留首次出现顺序去重；视觉观察 `observation_key` 仍严格唯一，因为同键双观察语义不明确。重复引用不再构成整份材料的失败。
4. **错误路径可诊断**：`unique(values, path=...)` 在错误详情里带 JSON 路径，后续再出现重复键可以直接定位，不必靠猜。

### 真实复测

`34.png` 重跑 `JOB-09856aaa-618b-47e0-922c-176fb37bc8ef` **succeeded**，发布 `MAT-08d051d3-2800-47b1-84a4-ae773d99c288`：

- `performance_contract`，`needs_review`；
- 文件说明概述“合同验收条款页、第 4 页、货物/工程验收标准与不合格处理”；
- 事实 `contract_subject` 为 clear、3 条来源；`document_number` 为 absent、0 条来源；
- 说明与事实均可回到页面来源，材料没有因“有说明”自动 usable/pass。

本次只证明 34.png 在该次真实调用中可通过，不证明 47 张全量已通过；此前 47 张批次仍记录为 8/47 时在 34.png 失败。后续若其它页面继续出现视觉观察键或分块覆盖错误，再按同样原则处理：**格式噪声可在服务端无损归一；语义歧义必须保留为冲突/待复核，不能静默变成通过。**

### 验证

- `backend/.venv/bin/python -m pytest tests/test_s07.py -q`：**60 passed**（新增重复事实保留为冲突、重复来源 ID 去重两项）；
- 全量：**254 passed, 1 skipped, 1 warning**（92.93s）；
- 前端未改，无需重新构建；本地改动未提交、未推送、未部署。

## 2026-12-06 追加：人工三组业绩材料跑通

用户要求先提交此前改动，再推进“A. 先人工三组跑通”。本轮没有做自动聚类：三组边界由人工按原页码给出（18–25、26–30、31–40），系统只在人工指定的成员上创建 `evidence_set`。组产物是追加的关系材料，不删除、不覆盖成员原页；成员 atomic 仍为 current，组通过 `group_members`、`leaf_material_ids` 和成员并集表达关系，因此当前列表会同时看到成员和组，不能把“出现一个组”理解成原始材料已被删除。

### 为真实材料跑通修正的三处边界

1. **同一事实的多条引用中只丢弃不可核验的额外项。** 45 页真实页面的一个事实可能同时给出可逐字命中的引用和一条改写/重复引用。现在只在至少一条 `source_ref` 仍通过原有严格校验（block 属于本候选、quote 在原文中逐字存在）时，丢弃其余不可核验项并追加“多条原文引用部分不可核验”的复核问题；不存在的 block_id 仍失败，若没有任何可核验引用仍按原样失败关闭。不是把“有值无来源”放宽成通过。
2. **页面边缘短碎片和孤立单字符 OCR 不再无限阻塞发布。** `18.png` 的印章/表格碎片曾产生 6 个高置信单字符未归属块，`20/22.png` 的扫描边缘产生短英文/符号碎片，模型拒绝把它们编成业务事实是合理的，但旧策略会让整批停在 `MATERIAL_EXTRACTION_INCOMPLETE`。现在仅对 OCR-only、已交付页面、位于外 8% 边缘的短非中文碎片（≤16 字符，置信度 <80，超过 8 字符须含标点）或孤立单字符（置信度 <98）保留为 `quality_fragment_block_ids`；它们仍在 `unclassified_block_ids` 中可见，不删除、不归组、不生成事实，材料继续 `needs_review`。可读的高置信业务词/原生文字未归属仍阻止发布。
3. **`evidence_set` 允许真实项目的多主体。** 同一业绩包天然可能同时出现采购方、供应商、发票购买方/销售方和签字人；旧逻辑把任一不同的 `entity_name/person_name/product_model` 都判 422，导致第一组无法创建。现在仅 `evidence_set` 允许字段差异，冲突的组级字段置空并追加“成员主体/人员字段不一致，证据集保留各成员原值”的复核问题；`same_document`/`duplicate_views` 的主体冲突仍拒绝。组级字段仍不是证明，成员原值不被改写。

### 真实运行结果

| 组 | 文件 | 提取任务 | 组产物 | 文件/事实 | 成员角色 | 覆盖 |
|---|---|---|---|---|---|---|
| 南昌理工学院智能教学与实验室项目业绩材料 | 18–25（8） | `JOB-3363b1db-8d0b-498a-8b1f-d46b401bf3bd` succeeded | `MAT-212cf05a-dc17-43d6-9c50-533fcc1044ce` | 8 / 20 | 6 contract、1 invoice、1 acceptance | complete=true，all_blocks_classified=false；28 个未归属块中，20 个被质量碎片规则覆盖、21 个被低置信规则覆盖（两类可重叠），均不阻塞 |
| 南昌工学院三期A1#综合楼智能化系统工程项目业绩材料 | 26–30（5） | `JOB-ee23eec1-9bec-4e1b-9c93-58246f1a129a` succeeded | `MAT-3ff2841a-5379-4f06-bfd6-03da5a37f4b8` | 5 / 13 | 2 contract、1 supporting、1 invoice、1 acceptance | complete=true，all_blocks_classified=true |
| 江西司法警官职业学院2025年20间智慧教室建设项目业绩材料 | 31–40（10） | `JOB-95815989-54b2-4878-ae3b-3e816e83297a` succeeded | `MAT-bb40e901-fedd-43c7-be00-564818202767` | 10 / 28 | 9 contract、1 announcement | complete=true，all_blocks_classified=false；11 个未归属块中 9 个质量碎片、10 个低置信上下文 |

三组的 `file_ids` 均等于成员文件并集，组事实数均等于成员事实数之和（20/13/28），所有组事实的 `source_refs.block_id` 都在组 `source_block_ids` 中（缺失 0）；三组均为 `relation_kind=evidence_set`、`material_type=performance_package`、`extraction_state=needs_review`。第一组创建时先因多主体返回 422（`INPUT_INVALID`），修正 `evidence_set` 规则后创建成功；这不是放宽 `same_document`。

第一组的提取并非一次成功：最早 `JOB-368973e6-852f-460f-92cb-a44a8c9ecc57` 在 25.png 的第 3 条事实第 2 个引用处报 `AI_OUTPUT_INVALID`；修额外引用后，`JOB-d6f00b24-2456-47d8-bfd3-229407e8d824` 与 `JOB-f47db1f9-3c38-459b-b628-9f60243b6e4d` 又因未归属碎片报 `MATERIAL_EXTRACTION_INCOMPLETE`，均未发布部分结果；最终 `JOB-3363b1db-8d0b-498a-8b1f-d46b401bf3bd` 才完整发布 8 份材料。保留这些失败记录，避免把“最后成功”写成“首次即成功”。

### 边界与未完成

- 三组只证明人工边界下的提取、归组和成员定位可跑通，不是材料语义准确率、资格结论或完整投标闭环验收；所有材料仍 `needs_review`，`image_semantics_verified=false`。
- 未运行 WF03 核验；组和成员仍不能作为正式可用证据。
- 47 张全量没有在本次重跑；本轮只覆盖 23 张分组材料，其余材料仍按原状态保留，不能据此宣称 47 张全量通过。
- 组不自动删除/替换成员，避免丢失原页和历史；若后续产品要求“组视图隐藏成员”，应作为独立的展示/版本决策，而不是在归组事务里静默删除来源。

### 验证

- `backend/.venv/bin/python -m pytest tests/test_s07.py -q`：**63 passed**；
- 全量：**257 passed, 1 skipped, 1 warning**（93.94s）；
- 新增用例覆盖：一条有效引用加一条不可核验引用仍保留事实、无有效引用仍失败、页面边缘/单字符质量碎片保留、`evidence_set` 多主体允许而 `same_document` 仍拒绝；
- 未改前端；未推送、未部署。

## 2026-12-06 追加：剩余 22 份材料逐个提取与分类归组

上一轮只覆盖了人工指定的 18–25、26–30、31–40 三组；本轮把其余 22 张材料图（2–17、41–47）**逐张、单文件**运行 WF02，再按业务用途归组。不是一次 22 张批量任务，也不是自动聚类。

### 逐个提取结果

22/22 均 `succeeded`，全部发布为 `needs_review`。除 8.png、43.jpg 外，其余 20 张均 `coverage.complete=true`、`all_blocks_classified=true`；8.png 有 3 个低置信 OCR 辅助上下文块（其中 1 个同时是质量碎片），43.jpg 有 6 个低置信上下文块，二者仍 `complete=true`、`all_blocks_classified=false`，没有被伪造成事实。

| 文件 | 任务 | 材料 | 覆盖 |
|---|---|---|---|
| 2.png | `JOB-11b13d0a-d419-41d6-9d0e-54acdb8039a0` | `MAT-c2174d7c-2663-433d-bc9a-325eb2942129` | 完整/全分类 |
| 3.png | `JOB-fdf7ba6b-b88d-4b2a-b3d0-d5dbc5bf2a2d` | `MAT-dd6163f3-5a10-4ee1-900a-c42c301036cb` | 完整/全分类 |
| 4.png | `JOB-0f5c25fa-a50c-4000-b0f2-653c0a044d7a` | `MAT-64512d64-ada6-437c-ac56-0490b92428a5` | 完整/全分类 |
| 5.png | `JOB-99c24640-c81a-4712-9616-73196158640d` | `MAT-946caaab-13e3-4ac2-999f-3307d61e3f72` | 完整/全分类 |
| 6.png | `JOB-0a8b68f2-cd86-4ec0-819d-15782188a19a` | `MAT-f21e28cb-24c0-409b-9f37-7e6331452746` | 完整/全分类 |
| 7.png | `JOB-b157702d-a811-45e4-8b72-31c71d791450` | `MAT-46dc5f52-cd15-4f3a-a480-3dce7ef03589` | 完整/全分类 |
| 8.png | `JOB-6e790887-a7b5-4d33-a8b0-3ddee5d7e114` | `MAT-76e96b70-a4b3-40bd-ab15-00ef3fbb5730` | 完整/未全分类（3 低置信） |
| 9.png | `JOB-e5ce6826-702a-491e-951c-e691053cc329` | `MAT-6b69427f-d7c6-48d2-96dc-6914afa9987a` | 完整/全分类 |
| 11.png | `JOB-80da2f54-dac9-487f-9f09-62860716f97b` | `MAT-56a63e70-99d3-4739-a05e-abf31291472f` | 完整/全分类 |
| 12.png | `JOB-979810ec-91f4-4142-98f2-0dedd2431d6f` | `MAT-61d94569-b46d-4513-8539-e6d26d0a6e0b` | 完整/全分类 |
| 13.png | `JOB-42dfa9c5-ac3c-42bc-95a3-19a51a8352fd` | `MAT-376c004c-70a1-411e-91e0-d5ae9a0ef809` | 完整/全分类 |
| 14.jpg | `JOB-6076ef10-9068-489b-8934-0603626f02e7` | `MAT-31328c01-5e2e-4e9f-90b6-66f64983dcfb` | 完整/全分类 |
| 15.jpg | `JOB-49a2928d-b697-402c-8e25-ebef8fd0f6e4` | `MAT-15f1bc76-6716-42f7-89f6-3a67c63f01e0` | 完整/全分类 |
| 16.png | `JOB-35923e9c-f947-448b-987a-284f28f27b17` | `MAT-2cde15a4-3241-4b08-9a69-3bee33411202` | 完整/全分类 |
| 17.png | `JOB-838334e3-7b4b-4597-a7eb-df9adccb8e17` | `MAT-6fad84ab-8f46-4a1f-9c7a-dc04613b3469` | 完整/全分类 |
| 41.jpg | `JOB-79abb6e5-3ae0-46c9-aa65-f3401f996ad5` | `MAT-7ca0926a-01fe-4d98-91e8-47399bdec759` | 完整/全分类 |
| 42.jpg | `JOB-5a77278d-f1f5-4d17-82c0-532abc9fc4fa` | `MAT-a7c4ea4f-1341-4d13-9d8e-a10c28aae1df` | 完整/全分类 |
| 43.jpg | `JOB-b46867d2-e54b-4368-bb91-b00b35dcca66` | `MAT-01f19e39-c6cf-4928-a576-eb13321978a8` | 完整/未全分类（6 低置信） |
| 44.jpg | `JOB-346d810d-623c-43ff-a560-fabdec6e57b9` | `MAT-8918c870-4180-413e-842f-7f5c563ba3ba` | 完整/全分类 |
| 45.jpg | `JOB-75776461-643d-432a-9e7b-0480f0094cbf` | `MAT-a72cea1e-ba6d-40fc-ba10-ccdaa080679f` | 完整/全分类 |
| 46.jpg | `JOB-6d3fc45b-019e-422d-81d1-9e18d9d021a8` | `MAT-4676b343-964d-4220-b162-5e8b1ec6c011` | 完整/全分类 |
| 47.jpg | `JOB-f2016d4e-c947-4a70-9768-bfb793c5b528` | `MAT-8a787d3f-f1a8-402b-8b70-c1fee8d7a88d` | 完整/全分类 |

### 分类与归组结果

| 组 | 成员 | 组产物 | 规则 |
|---|---|---|---|
| 黄顺丛-智能化系统集成项目经理证书（重复视图） | 5、16 | `MAT-5eb0b10c-36a5-4d15-bfc8-b186219fa11d` | `duplicate_views`，canonical=5；同一证书号 B26048630042069309 的整页/内页 |
| 周名良-弱电系统工程师证书（重复视图） | 6、17 | `MAT-d43e368c-9e09-4bcc-9711-8dffd9007f1c` | `duplicate_views`，canonical=17；同一证书号 B26126430042068943 的整页/内页 |
| 企业纳税与社保缴纳证明 | 7、8 | `MAT-f6ae8416-36d0-490c-ba66-1b75fc1f2916` | `evidence_set`；社保费完税证明 + 增值税等完税证明 |
| 企业信用查询材料（含查询入口与无结果页面） | 9、10、11、12、13 | `MAT-beb52207-2bc9-4149-bfbe-59f11c99276d` | `evidence_set`；查询入口作为 supporting，查询结果作为 query；不把首页当结果 |
| 刘正优-项目人员资格材料 | 3、4、14 | `MAT-d49a7793-086f-479d-b764-b5d7637e0397` | `evidence_set`；两张不同证书 + 身份证，同一人员 |
| 黄顺丛-项目人员资格材料（姓名待核对） | 5、16、15 | `MAT-2cd1b22a-5bf6-42d4-8276-062f3a1bd8fc` | `evidence_set`；嵌套重复视图证书 + 身份证；姓名有单字差异，组级人员置空 |
| 企业信用等级与荣誉证书（AAA级） | 41–47 | `MAT-e245f0af-b5d7-4b90-a953-6dfe7b31fb2e` | `evidence_set`；7 份不同证书，同一评价机构和有效期 |

1.png（营业执照）和 2.png（银行资信证明）保留为 atomic；至此 47 张材料图都有 current 产物：47 个 atomic + 10 个组（原有 3 个业绩包 + 本轮 7 个组），共 57 个 current material，文件覆盖缺失 0。组是关系叠加，不删除成员原页；当前列表同时出现组和成员。

### 本轮修复：证据集不提升单成员字段

复核 41–47 时发现，44.jpg 是“诚信企业家”证书，只有它写了刘正优；旧逻辑会把刘正优提升为整个荣誉证书组的 `person_name`，让人误以为七份证书都是个人荣誉。4.png 的颁发机构、10.png 的查询主体也有同类问题。已改为：

- `evidence_set` 只有**至少两个成员都有该字段且值一致**时才保留组级字段；
- 只有一个成员有值时，组级字段置空，追加“组级{主体/人员/产品}字段仅来自部分成员，证据集不将其提升为组字段”的复核问题；
- `same_document`/`duplicate_views` 的原有主体冲突拒绝逻辑不变；
- 示例结果：企业信用荣誉组 `person_name=null`；刘正优组 `entity_name=null`、`person_name=刘正优`（三份成员一致）；黄顺丛组因 5/16 的“黄顺从”与 15 的“黄顺丛”冲突，`person_name=null` 并保留双方原值。

测试新增 `test_evidence_set_does_not_promote_single_member_person`。

### 仍需人工核对的数据质量（未自动改正）

- 7.png 的主体 OCR 为“江西枫旺科技有限公司”，8.png 为“江西帆旺科技有限公司”；纳税组组级主体置空并生成冲突问题。没有把“枫”静默改成“帆”。
- 15.jpg 身份证姓名为“黄顺丛”，5/16 证书 OCR/模型为“黄顺从”；黄顺丛组组级人员置空，提示核对。模型误读没有被人工伪造的 OCR 覆盖。
- 11.png 查询主体出现“江西只于/航旺”，13.png 出现“江西航旺”；已保留为待核对问题，不当作已确认的“江西帆旺”。
- 9.png 只是信用中国首页，未显示查询主体和结果；作为查询材料组 supporting，不当作“无记录”结论。
- 8.png、43.jpg 的未归属低置信块保留在 `low_quality_ocr_context_block_ids`，材料仍 `needs_review`。
- 3/4/6 的证书日期、证书编号、等级存在 OCR 疑问；41–47 为第三方信用评价证书，不是政府行政许可；全部不能据此作资格通过结论。

### 边界与验证

- 22/22 单文件任务成功，但这是一次一张的逐个验证，不是“47 张一次批量”验收；47 张当前都有产物不等于 47 张批次已通过。
- 所有 22 份新材料及 7 个新组仍 `needs_review`，未运行 WF03，不能据此给出资格通过/不通过。
- `backend/.venv/bin/python -m pytest tests/test_s07.py -q`：**64 passed**；全量：**258 passed, 1 skipped, 1 warning**（95.77s）。
- 文档校验通过；未改前端；未推送、未部署。

## 2026-12-06 原型：c02 证据清单 manifest（只读）

用户提出用 JSON“说明书”按层级引用：清单要求 → 项目数量实例 → 材料组/文档 → 文件/页。先做最小原型，只验证 c02（近三年同类业绩）的层级、引用与数量，不写库、不改 WF03、不做前端。

### 原型结构

| 层级 | 原型字段 | 例子 |
|---|---|---|
| L1 清单项 | `checklist_item_key` | `c02` |
| L2 项目实例 | `instances[].instance_key/title` | `c02-p1` 南昌理工学院项目 |
| L3 材料节点 | `materials[].role/material_ids` | 合同节点 6 页、发票、验收单 |
| L4 文件/事实 | 服务端解析 `material_ids → file_ids/facts` | 合同第 1–6 页 |

合同多页仍以多个 atomic 材料存在，manifest 用**一个 contract 节点 + 多个 `material_ids`** 表示同一合同文档；发票、验收单、中标公告各自独立。当前不把 manifest 当第二个归组来源，因此没有 `group_id` 字段，也没有新表/迁移。

JSON 样例见 [evidence_manifest_c02.example.json](../prototypes/evidence_manifest_c02.example.json)（示例 ID，不是真实项目数据）。服务端 schema 在 `backend/app/schemas/manifests.py`，生成/校验逻辑在 `backend/app/services/evidence_manifest.py`。

### 只读接口

`GET /api/v1/projects/{project_id}/evidence-manifest/c02`

- 从当前 `performance_package` 组的成员角色生成 c02 的三个项目实例；
- 校验引用材料是否为当前项目有效、叶子是否重叠、合同角色是否缺失、验收报告是否齐全（仅影响满分）、数量是否在提示区间；
- 返回 `valid`、`issues`、`manifest`、解析后的 `instances` 和 summary；
- **不**创建 manifest 行、不递增 `input_revision`、不调用 WF03。

### 真实项目结果

项目 `PRJ-98462dfb-8c5f-4508-abc5-73022bc6c002`，输入版本 43：

| 实例 | 材料节点 | 解析结果 |
|---|---|---|
| c02-p1 南昌理工学院智能教学与实验室项目 | 6 页合同 + 发票 + 验收单 | 8 材料 / 8 文件 |
| c02-p2 南昌工学院三期A1#综合楼智能化系统工程项目 | 2 页合同 + 发票 + 验收单 | 4 材料 / 4 文件 |
| c02-p3 江西司法警官职业学院2025年20间智慧教室建设项目 | 9 页合同 + 中标公告 | 10 材料 / 10 文件；未提供验收报告（只影响满分，不是资格门槛） |

汇总：3 个项目实例、22 个材料、22 个文件、60 条事实；`valid=true`。（这段是最初原型记录；其“缺 acceptance 是材料不完整”的判断已在 2026-12-06 纠正：验收报告只影响满分，不是资格门槛，详见后文。）

另有 32 个当前材料未被 c02 直接引用（属于其他资格/人员/信用要求）；已排除“容器组本身未被引用、但其中合同页已被引用”的业绩包，接口按 `unreferenced_current_material_ids` 原样列出，不把它们藏进 c02。接口重复请求返回相同内容，项目 `input_revision` 前后均为 43。

### 测试与边界

- 新增 `backend/tests/test_evidence_manifest.py`：4 passed，覆盖层级解析、过期/重叠引用拒绝、从当前业绩包角色生成、接口只读。
- 全量后端：**262 passed, 1 skipped, 1 warning**（96.77s）。
- 文档校验：通过（39 个 Markdown、101 个本地链接、82 个 schema 定义；`documentation_validation_passed=true`）。
- 这一节记录的是 **c02 单清单项、只读 API/JSON 原型**；当时没有前端树、manifest 持久化、instance-aware WF03、评分汇总或自动按文件夹归组。前端树和材料归类已在同日后续加入，但 manifest 持久化和 WF03 仍未接入。
- 当前合同节点引用的是已有业绩包里的 atomic 页，不新建“合同文档组”；后续若要让 WF03 使用，需要补 manifest 版本/冻结、合同多主体规则和 instance-aware 核验，不能直接把本预览当正式结论。

### 2026-12-06 前端只读页

新增工作台页签 `/projects/{id}/evidence`（“证据清单”），页面 `frontend/src/features/workbench/EvidenceManifest.tsx` 调用只读接口：

- 顶部说明这是 c02 的只读原型，明确“结构校验通过 ≠ 资格或评分结论”；
- 汇总项目实例、引用材料、文件、按原文预计得分与缺合同实例；
- 每个项目实例一张卡，列出合同文档/发票/验收/公告的材料数、文件数、事实数、类型与状态；
- 页面曾把 `c02-p3` 缺 `acceptance` 显示为“待补：验收单”；该逻辑错误，已在 2026-12-06 改为“按原文每项 1 分”，不把验收报告当资格门槛；
- 合同多页节点可展开查看 material IDs、file IDs 和标题；
- 底部列出未被 c02 直接引用的当前材料数量，并提供原始 JSON 展开；
- 没有编辑、确认、归组或运行 WF03 的按钮。

验证：`npm run typecheck` 通过；`npm run build` 通过（Vite 1489 modules，仅有既存 chunk 体积提示）；开发服务器 `:5173` 的 `/evidence` 路由返回 200，Vite 代理上的 c02 接口返回 `valid=true`、3 个实例、22 个材料。该页面仍是只读原型，不改变材料事实，也不能作为资格或评分依据。

### 2026-12-06 纠正 c02 验收语义，并归类其他清单项

**纠正：验收报告不是 c02 的硬性门槛。** 原文既写“业绩需同时提供合同复印件加盖公章和验收报告”，又明确“只提供合同未提供验收报告的只得 1 分”。因此：

- 合同是该项目业绩成立的必需证明；
- 验收报告是拿满 2 分/项的条件，不是资格门槛，也不是“缺材料”；
- `c02-p3` 现在不显示“待补验收单”，而是显示“按原文每项 1 分”，并说明合同业绩已成立；
- c02 汇总从“缺 1 个验收角色”改为“按原文预计 5/6 分”，不再产生 `MISSING_REQUIRED_ROLE` warning。

接口修正后的真实结果：3 个实例、22 个材料、22 个文件、60 条事实、`valid=true`、0 个缺合同、预计 5/6 分；`c02-p1/p2` 合同+验收报告各 2 分，`c02-p3` 只有合同得 1 分。`input_revision` 仍为 43，接口只读。

**其他材料归类：** 新增只读接口 `GET /api/v1/projects/{project_id}/material-classification`，按当前 18 个核验清单项归类当前材料节点。它不是核验结论，只回答“这个材料看起来属于哪个清单项”：

| 结果 | 数量 |
| --- | --- |
| 清单项 | 18 |
| 已关联材料 | 7（q01/q02/q04/q05/q07/q08/c02） |
| 无直接材料 | 7（q03/q06/q09/c01/c03/c04/c05） |
| 不适用 | 4（q10–q13） |
| 当前材料 / 归类节点 | 57 / 12 |
| 已关联节点 / 其他桶 / 未归类 | 7 / 5 / 0 |

归类口径：

- 业绩包按一个节点显示，合同页、发票、验收报告仍计入“覆盖份数”，不重复列出；
- 纳税与社保混合组同时关联 q04/q05，不强行拆成两个组；
- 信用查询组同时关联 q07/q08，但不把 q09 硬塞进去：现有材料没有“政府采购严重违法失信名单”页面，明确留空；
- 银行资信证明是 q02 的允许证明之一，不因没有财务报告而自动判缺口；
- 人员证书 4 个节点、AAA/荣誉证书 1 个节点放入“其他桶”，不冒充 q11/q12 或资格证明；未归类节点为 0。

新增页面 `/projects/{id}/classification`（“材料归类”），展示 18 个清单项、可展开的材料节点、缺口说明和其他桶；页头明确“已关联 ≠ 满足要求”。前端 `npm run build` 通过（1490 modules）；新增页路由与 Vite 代理均返回 200。后端全量 **265 passed, 1 skipped**（99.10s）。
Headless Chrome 实际渲染校验（`--dump-dom`，非仅构建）：证据清单页出现“按原文预计得分 5 / 6”“按原文每项 1 分”，全页无“待补”；材料归类页出现“18 个清单项 / 已关联 7 / 无直接材料 7 / 不适用 4”“57 个当前材料 → 12 个归类节点”“未归类 0”，并可展开人员与荣誉其他桶。


### 2026-12-06 新建项目全流程回归（同一标书 + 同一 47 页证明材料）

用户追问“换一个新项目，按同一套流程还能不能工作”。本次没有复用旧项目的组、复核或核验结果，而是新建项目 `PRJ-0d51b8ce-4491-4076-9455-e43f0d5a663c`（“回归-数字孪生大屏-全流程”），用同一份招标文件和 `data1` 的 47 页图片重新走一遍：

| 环节 | 现场结果 |
| --- | --- |
| 新建项目 / 上传 | 1 个招标 `.docx` + 47 个材料图片，共 48 个文件；全部解析成功 |
| 要求提取 | `JOB-edabead5-7a54-4501-adab-786a9ac2be63` 成功，发布 **82 条要求**；核验清单仍为 **18 项**（资格 13 + 商务 5，q10–q13 不适用），无未投影清单项 |
| 材料提取 | 47 页中 **46 页形成当前 atomic 材料**；`42.jpg` 一次失败（`MATERIAL_EXTRACTION_INCOMPLETE`），未强行发布；`18.png`、`23.png` 首次失败后重试成功，`46.jpg`、`47.jpg` 后补成功 |
| 人工归组 | 9 个当前组：3 个业绩包 + 纳税社保 + 信用查询 + 3 个人证组 + 1 个荣誉组；当前材料合计 **55 个**（46 atomic + 9 组） |
| 证据清单 c02 | 3 个项目实例、22 个材料、22 个文件、58 条事实；`missing_required_roles=0`，**按原文预计 5/6 分**：p1 江西司法警官只有合同 1 分、p2 南昌理工 2 分、p3 南昌工学院 2 分 |
| 材料归类 | 18 个清单项：已关联 **7**、无直接材料 **7**、不适用 **4**；55 个当前材料 → 11 个归类节点（已关联 7、其他桶 4）、未归类 **0**；其他桶为人员 3 个节点、荣誉 1 个节点 |
| 核验 | 选择 q01/q02/q04/q05/c02 复核；当前提取结果中前四项指向同一条合并要求，去重后实际提交 **2 条唯一要求**，`JOB-140eb1cd-7fb1-44d6-95da-ff4509407565` 成功，2 条核验均为 `needs_review`；没有把预览或“已关联”写成通过 |

前端实际渲染（headless Chrome，非仅构建）：新项目 `/evidence` 出现“项目实例 3 / 引用材料 22 / 按原文预计得分 5 / 6 / 缺合同实例 0”，并明确“验收报告不是资格门槛”；`/classification` 出现“清单项 18 / 已关联 7 / 无直接材料 7 / 不适用 4”“55 个当前材料 → 11 个归类节点”“未归类 0”。路由和 Vite 代理均正常。

结论：**换新项目后，同一套流程可以正常走到上传、解析、要求提取、材料提取、归组、只读证据清单、材料归类、WF03 核验和待办**；但不是旧项目结果的自动克隆。必须重新归组、重新确认要求、重新核验；材料提取仍有非确定性，`42.jpg` 这次失败说明质量守卫会拒绝不完整产物，不能用“材料缺失”或“已满足”替代人工判断。本次只证明流程可运行和界面/接口一致，不证明业务准确率，也不改变任何旧项目数据。

产物：`/tmp/zb_e2e_final.json`（本项目汇总）、`/tmp/zb_e2e_final.log`（归组和复核日志）、`/tmp/new_evidence_dom.html`、`/tmp/new_classification_dom.html`（页面渲染快照）。

## 2026-12-07 文件夹默认合并理解

用户反馈：上传前已经把同一份材料的文件放在同一个文件夹，希望默认按文件夹作为一份材料，同时保留程序对“不同材料自动拆开”的校验。

实现：

- `MaterialExtractionRequest.group_by_folder`（默认 `false`，前端材料提取默认勾选）：按 `relative_path` 的**直接父文件夹**分组，同一文件夹的文件进入一次 WF02 调用；根目录文件各自独立，不把整个项目根目录当成一个包。显式传入 `package` 时优先，文件夹提示不生效；旧客户端不传该字段，行为保持原样。
- 文件夹组会传入一个 `MaterialPackage` 提示：标题取文件夹名，`relation_hint=same_document`，并在 instructions 中明确“不同材料/不同文档/主体或编号冲突必须分别输出候选，不能为了满足包边界强行合并”。因此文件夹只是候选边界，不是事实，也不是自动归组。
- `provenance` 增加 `package`、`package_origin=manual|folder`、`folder`。单个文件夹只产生一个候选时，材料标题使用文件夹名方便识别；同一文件夹被模型拆成多个候选时保留模型标题，避免把文件夹名当成合并证据。候选仍逐项经过原 WF02 schema、来源、物理页码和 coverage 校验。
- 前端材料页增加“按文件夹各作为一份材料”（默认开，提示当前文件夹/根目录文件数量）；勾选“这些文件是同一套材料”时自动禁用文件夹提示。材料详情显示“整理边界：上传文件夹/手动材料包”。
- 上传弹窗补充提示：同一文件夹默认按一份材料理解，内容显示不同材料时仍会拆开。`relative_path` 仍只作目录元数据，不能作为事实证明或磁盘路径。

验证：

- `backend/.venv/bin/python -m pytest backend/tests/test_s07.py -q`：文件夹/材料包相关 **5 passed**；覆盖同文件夹合并为一张卡、混合文件夹仍由 AI 拆成多张、根目录文件独立、显式 `package` 优先于 `group_by_folder`。
- 全量 `backend/.venv/bin/python -m pytest backend/tests -q`：**276 passed, 1 skipped, 1 warning in 115.16s**。
- `npm --prefix frontend run build` 通过（JS 1,278.60 kB / gzip 402.28 kB，CSS 55.79 kB / gzip 11.52 kB）。
- 新增/更新测试：`backend/tests/test_s07.py`、`backend/tests/test_s03.py`；契约 `docs/current/contracts/openapi.json` 增加 `group_by_folder`，`docs/current/contracts/README.md` 与 `docs/current/03_API与接口契约.md` 同步说明。
- 无头 Chromium 实际渲染材料库：勾选文件后“按文件夹各作为一份材料”默认选中；勾选“这些文件是同一套材料”后文件夹选项禁用；关闭文件夹选项后提示改为“逐份识别”。只做了界面状态检查，没有提交新的提取任务或修改项目数据。

限制：文件夹只提供默认边界，不能保证真实模型一定正确拆分或合并；未用新的真实模型批次重跑 47 张材料，不能把本次测试当作业务准确率或全量验收。材料组仍须人工确认，不能由文件夹或包名自动创建。

## 2026-12-07 方案 B：OCR 降为辅助证据，降低整批失败

用户确认采用方案 B：OCR 仍参与阅读，但不再承担“每个事实必须能逐字回引”的证明责任；扫描件以页面图像/视觉观察为主，原生文字继续严格逐字引用。同步检查“关闭 OCR 开关”后决定**暂不做该开关**：当前 `ZB_OCR_PROVIDER=none` 会让图片页进入 `TEXT_COVERAGE_UNRESOLVED`、解析变 `partial`，进而阻断材料选择、扫描招标提取和补材，不是“关闭后仍正常”的产品级能力；改造成跨解析、招标、材料、核验、补材和前端的改造，超出本轮授权。

实现：

- `wf02.txt`：来源优先级改为原生文字逐字引用、视觉观察或确实逐字匹配的 OCR；OCR 不再是必填项；扫描件优先写视觉观察；`clear` 无任何来源时要求模型改为 `unclear`；OCR 未归类可作为辅助上下文，不再要求为了“完整率”硬塞；原生文字仍不能漏。
- `validators.materials`：先逐条检查来源范围和方法伪装，伪造/越界块仍硬失败；原生文字引用仍按连续子串校验；OCR 引用无法逐字核验时，若有视觉观察或另一条有效引用，只丢弃坏引用并留复核问题；若只有 OCR 坏引用，事实降级为 `unclear`、清空假引用，不再让整批 WF02 失败；原生文字坏引用没有任何有效来源时仍失败。
- 清晰事实无 `source_refs`/`visual_refs` 时，不再报 `清晰事实缺少来源` 导致整批失败，而是保留原值、置为 `unclear` 并追加复核问题；该事实不能支撑 WF03 通过。
- OCR 未归类块由校验器自动补入 `unclassified_block_ids`；材料覆盖率新增 `ocr_unclassified_block_ids`/`blocking_unclassified_block_ids`。只有原生文字未归类才阻断 `coverage.complete`，OCR 未归类保留提示并强制 `needs_review`，不影响图片覆盖、未解决资产和页就绪的严格判断。
- 材料状态新增“仅 OCR 来源不能自动 usable”：视觉来源原本已强制 `needs_review`，现在纯 OCR 来源同样保持 `needs_review`，直到人工确认；人工确认/修订路径的既有 `human_verified` 门槛不变。
- 弱的新提取不能静默替换人工确认的 `usable`：旧当前集合中存在 `usable`、而新批次不能全部达到 `usable` 时，不切换当前集合，新产物只留历史，任务明确 `MATERIAL_EXTRACTION_INCOMPLETE`，避免自动降级覆盖人工确认结果。

测试与边界：

- `backend/.venv/bin/python -m pytest backend/tests/test_s07.py -q`：**70 passed, 1 warning**。
- `backend/.venv/bin/python -m pytest backend/tests/test_s05.py -q`：**65 passed, 1 warning**（提示词装配未破坏）。
- 全量 `backend/.venv/bin/python -m pytest backend/tests -q`：**280 passed, 1 skipped, 1 warning in 103.12s**。
- `python3 docs/current/design_source/validate_documentation.py`：通过。
- 新增/调整用例覆盖：清晰事实无来源降级、OCR 坏引用无视觉时降级、原生文字坏引用仍失败、OCR 未归类不阻断发布、弱批次不替换 usable；视觉坏块、伪造 block id、越界区域等既有硬失败用例保留。

限制：以上为显式模拟语义和确定性边界测试，不是真实模型业务准确率验收；未重新跑 47 张真实材料，未启用 OCR 开关，也没有把 OCR 未归类、视觉观察或人工确认写成自动通过。材料仍须人工复核，WF03 仍须满足 `usable`/人工确认门槛。

## 2026-12-08 真实失败复盘后的五项容错

背景：真实项目 `PRJ-69dbfa1b-20b1-470e-ab89-f12552bc4482` 在 2026-12-08 的 7 次材料任务中 5 次失败。失败并非单一 OCR 错字：两个任务在候选事实引用处报 `原文引用不存在、超范围或摘录不匹配`；一个任务的 32 个候选因 1 个 unknown 导航页和 pending 文件被整批置为 superseded；两个任务分别因可选归组建议、10 个 OCR 块同时进入候选与 unclassified 而失败。逐任务证据保留在上轮分析记录中。

实现（详见 [S07](S07.md) 同日增补）：

- `backend/app/ai/validators.py`：候选引用错误增加精确诊断；同页 OCR 漏列可补入；OCR 重叠按候选消解；归组建议校验失败改为丢弃建议并生成复核问题；`refs()` 也带块级诊断。
- `backend/app/services/materials.py`：首次批次在覆盖完整、无旧 current、仅 unknown 不可发布时，发布已知子集并保留 unknown 历史；任务仍标记不完整。旧 current 仍优先，弱批次不替换。
- `backend/app/ai/prompts/wf02.txt`：明确不要依赖同页补全、不要重复归类、归组不合法会被丢弃，以及首轮 unknown 页面只留历史、部分发布不等于全批通过。

验证：S07 **77 passed**；全量 **287 passed, 1 skipped, 1 warning in 96.93s**；`npm --prefix frontend run build` 通过；文档校验通过。未重跑真实 40 页批次，未修改 OCR 开关，未提交或部署。

## 2026-12-08 文件夹失败隔离

此前一个文件夹的 WF02/引用校验失败会终止整批。现在每个上传文件夹独立执行和校验；失败文件夹写入 `output.failed_folders` 并继续后续文件夹。只有成功文件夹进入 coverage、provenance pins、文件启用和材料发布；失败文件夹保持 pending，旧 current 中属于失败文件夹的材料保守保留。部分成功任务返回 `MATERIAL_FOLDERS_PARTIAL`，没有成功发布时返回 `MATERIAL_FOLDERS_FAILED`。

处理记录详情和材料页提供“重试这个文件夹”，调用 `POST /projects/{id}/material-extractions/{job_id}/folders/{folder_index}/retry`；服务端从父任务失败记录解析文件并校验输入版本，通用整批重试被拒绝。详细业务原因、验证和限制见 [S07](S07.md) 同日增补；本轮为显式模拟边界，未重跑真实批次，也未降低引用/覆盖/旧 current 保护门槛。
