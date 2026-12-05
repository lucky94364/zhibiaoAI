# backend

当前实现以docs/current/progress和development_status.json为准；下方早期S01—S02能力说明为历史阶段快照，S08最新入口与限制见本文末节。

S01—S02 已实现工程骨架、11 张业务表、项目 CRUD（创建/查询/更新）、持久任务与独立串行 worker。未实现文件处理、OCR、AI 或核验业务。

本机 Python：`/opt/anaconda3/bin/python3.11`（3.11.7），依赖由 uv.lock 锁定。uv 0.13.8 本次装在临时目录 `/private/tmp/zb-uv/bin/uv`；普通终端需要先安装 uv 并加入 PATH，也可将下述 uv 替换为该绝对路径。

从项目根进入 backend：

```sh
cd backend
uv sync --frozen --python /opt/anaconda3/bin/python3.11
uv run --frozen pytest -q
uv run --frozen alembic upgrade head
uv run --frozen alembic current
uv run --frozen alembic check
uv run --frozen uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

若 8000 占用可改为 `--port 8001`。接口包括 health/capabilities、GET/POST /api/v1/projects、GET/PATCH /api/v1/projects/{id}、GET /api/v1/jobs/{id}、POST /api/v1/jobs/{id}/retry。OpenAPI `/openapi.json`，交互文档 `/docs`；只暴露已实现路径。完整设计仍在 docs/current/contracts。

配置自动加载根 `.env`（可复制 `.env.example`），环境变量优先。相对存储与 SQLite 路径以项目根解析，密钥用 SecretStr，响应不返回配置或密钥。CORS 逗号分隔。

capabilities 的 storage 为临时文件写读探测，database 为连接与 SELECT 1 探测，不代表业务持久层已完成。解析、OCR、转换和 workflow_api 当前均 unavailable，即使填入密钥也不会伪称适配已完成；mock 仅标记所选配置，未实现模拟工作流。

Alembic 当前 head 为 `0001_s02`，包含 11 张业务表及索引。API 不自动建表，请先迁移。运行数据在根 var/，不进入版本库。

另一个终端从 backend 运行：

```sh
uv run --frozen python -m app.tasks.worker
# 运维检查：恢复 300 秒无心跳的 running 任务后退出
uv run --frozen python -m app.tasks.worker --recover-only
# 恢复后最多领取一个任务
uv run --frozen python -m app.tasks.worker --once
# 临时端口 HTTP 创建/更新/重启验证，使用 var/s02_http_smoke.db 独立库
uv run --frozen python scripts/smoke_s02.py
```

任务由后续阶段的业务服务通过 JobStore.enqueue 创建，本阶段不开放任意任务提交 API。worker 当前无业务处理器；领取任务会明确失败 JOB_HANDLER_UNAVAILABLE，不伪造成功。5 秒心跳，过期任务转 interrupted，必须明确重试；不会自动重放。重试保留原任务与输入，生成 parent_job_id/attempt，旧 claim token 无法再提交。当前只支持单串行 worker。

写 API 必须提供非空 Idempotency-Key；X-Actor-Id 为本机操作标签。项目 PATCH 必须携带 expected_input_revision；context/scope 是完整对象替换，不是字段合并。内容变化递增输入版本、清空当前核验指针并退回 preparing，历史记录不改；仅改名称不递增业务输入版本。相同幂等键返回原始响应，同键异体或更换操作者返回 409。context.deadline 必须带偏移并以 UTC 存储，timezone 必须为有效 IANA 名称，截止日期由后端按该时区派生。

项目创建的幂等键全局唯一，PATCH 按项目和操作隔离，任务键按项目隔离。为了保持 11 张业务表，项目内部 operation_records_json 保存幂等结果，不额外增加业务表；当前适合试点规模，后续大规模使用再迁移独立账本。perform_once 支持在同一短事务内保护数据库副作用及幂等结果，不能把文件/网络写入当作数据库事务；相应文件副作用检查点在 S03/S09 实现。

已验证 SQLite；PostgreSQL 驱动与事务测试未运行。JSON 列中的多值来源归属及 review 的多态目标归属需要各后续业务服务校验，不能仅靠外键。当前快照只有表和类型，不生成或发布核验结果。

## S03 原件持久保存

新增 python-multipart 0.0.34，请 uv sync --frozen；没有新增迁移。POST /api/v1/projects/{project_id}/files 使用 multipart file、source_kind=tender/material、可选 relative_path，以及必填 Idempotency-Key。GET 同一路径为项目文件列表。GET /api/v1/files/{id} 为详情，/content 下载原件，/pages/{page_index} 返回 INPUT_NOT_READY。没有 parse API。

相同文件名独立 logical_file_id，版本为1，active_state=pending，不改变输入版本。不支持扩展名保留原件及失败记录并返回422（details.file_id）；支持扩展名也不表示解析成功，深层损坏检测与 DOC 转换在 S04。非法路径或超限请求不保留完整原件。限制文件 ZB_MAX_UPLOAD_MB，multipart 总量另加64KiB，包括 chunked 请求。

对象键由服务端计算。暂存 fsync、硬链接禁止覆盖、目录 fsync 后再提交登记和幂等账本。数据库提交前崩溃留下的对象可由同键同体重试校验复用；下载校验指纹。硬崩溃遗留无登记对象/.upload-* 不自动删除，需运维对照数据库审查；这不是跨文件系统/数据库的原子事务。存储目录应由服务账户独占管理。当前无认证，按全局文件ID查询沿用契约，项目列表隔离不等于生产鉴权。

验证：uv run pytest -q；进程重启验收 uv run python scripts/smoke_s03.py，使用 var/s03-smoke-* 独立库和存储。前端原型未改变。

## S04 解析、OCR 与页面来源

先 `uv sync --frozen`，再 `uv run alembic upgrade head`，启动 API 和独立 `uv run python -m app.tasks.worker`。新增迁移 0002_s04；给 files 增加 page_count，source_blocks 增加 document_artifact_id/native_anchor_json/visual_asset_id，允许 native-only Word 来源 page_index=null。没有改变 0001，也没有新增业务表。

POST `/api/v1/files/{id}/parse`，JSON `{}` 或 `{"force":true}`，带 Idempotency-Key。GET 文件详情现在返回 blocks、visual_assets、page_manifest；GET `/pages/{physical_page}` 返回真实 PNG。详情/页面可带 `?parse_job_id=JOB-...` 回看该文件历史产物。GET jobs 与 POST jobs/{id}/retry 沿用任务接口。解析任务按新 job 生成新产物；当前不启用缓存复用，仅记录含文件、库、配置、OCR 模型指纹的 cache_key。force 不会绕过发布版本检查。

原生 PDF 用 pdfplumber 取文字/表格、PDFium 2倍渲染。原文无可靠 bbox 时只标页级。每页包括独立 image_state/ocr_state；OCR 空、失败或未配置不删除图像，也不表示没有材料。PNG/JPEG 按 EXIF 方向及 Tesseract OSD（低置信度不旋转）保留方向变换；OCR 的像素框对应实际页面图。混合页仍运行 OCR，不凭原生文字跳过扫描区域。来源块 method 是 native_text/ocr，视觉观察/AI 尚未实现。

本机用 **Tesseract 5.5.1** 作为显式真实 provider（PaddleOCR 未安装，选择 paddleocr 时 unavailable，不静默替代）。安装 Tesseract 及 LibreOffice 后：

```sh
uv run python scripts/prepare_s04_runtime.py
# 复制根 .env.example 的 S04 配置到根 .env，并明确设置：
# ZB_OCR_PROVIDER=tesseract
uv run pytest -q
uv run python scripts/smoke_s04.py
```

准备脚本只操作 var/tools：下载并校验固定 sha256 的 tessdata_fast 中文模型，复制本机 eng/osd；macOS 用已有 Songti TTC 的第一字体生成本地 TTF（fonttools 为开发依赖）。其他机器需使用自己的合法 CJK 字体和实际 tessdata 路径。字体、模型不进 Git；模型来源 https://github.com/tesseract-ocr/tessdata_fast，中文模型 sha256=a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730。CLI 引擎、语言加载实测成功才把 OCR capability 标 available；默认仍 none。

根配置可用 ZB_TESSDATA_DIR、ZB_OCR_LANGUAGES、ZB_TESSERACT_BIN、ZB_LIBREOFFICE_BIN、ZB_WORD_FONT_DIR、ZB_PARSE_TIMEOUT_SECONDS、ZB_RENDER_SCALE。工具需在 API/worker 相同环境下可访问。`ZB_LAYOUT_CONVERTER=auto` 时只上传 Word 会调用 LibreOffice 自动生成冻结 PDF；上传配套 PDF 始终优先。`ZB_LIBREOFFICE_BIN` 可写绝对路径或相对项目根目录，留空则从 PATH 查 `soffice`；相对路径会在转换前按项目根解析，避免在临时工作目录下误判转换器不可用。本机 2026-12-05 用未跟踪的便携 LibreOffice 26.8.3.1 实测 Word-only：授权样本 34 页/304 块，分页与 36 页人工 PDF 不一一对应但内容一致。未安装转换器时仍只保留 Word 原文，不能按页引用。隔离临时目录/profile，受控参数和超时转换，字体目录由独立 Fontconfig 配置提供；保留冻结 PDF 和转换版本。DOCX 原生段落/单元格锚点不冒充物理页；字符缺口使 parse_state=partial，仍需人工抽查冻结版。原生段落/表格采用 python-docx 的段落索引和表格网格行/列索引，合并单元格可能有重复网格视图。

部分失败的技术 job 标 failed（可明确重试），file 可为 partial；成功页、旧块和旧产物保留。有效发布同时检查 file.current_parse_job_id、文件指纹、running/claim_token；迟到结果只留历史。普通上传文件始终 pending，本阶段不发布材料或替换版本。已生成页面图不代表模型已看图。中断任务需恢复后明确重试，不自动重放。

全测试需要本机真实中文 OCR/LibreOffice 与可用 CJK 字体；缺这些工具时真实测试会失败，不拿 fixture 冒充。已验证模拟 PDF/PNG 及合成 DOCX；公开 DOC 和授权真实 DOCX 的业务内容抽查尚未完成。依赖因官方源超时使用阿里云 PyPI 镜像，索引和精确版本已写配置/uv.lock。

## S05 AI 工作流与模型配置

WF01/WF02/WF03 由 `app/ai/port.py` 编排；`model.py` 负责通信请求与官方 Chat Completions 文本适配，validators 检查来源/条件/覆盖。默认 `ZB_AI_PROVIDER=mock`，候选源于确定性逻辑或显式测试 fixture；不是模型答案，不读取金标准。没有新增业务 API/处理器，要求及材料发布仍归 S06/S07。

2026-11-23 已取消集团 Agent 平台路线。真实文本配置使用根 .env：

```dotenv
ZB_AI_PROVIDER=internal_model
ZB_MODEL_BASE_URL=
ZB_MODEL_NAME=
ZB_MODEL_API_KEY=
ZB_MODEL_PROTOCOL=openai_chat
ZB_AI_TIMEOUT_SECONDS=120
ZB_AI_MAX_RETRIES=1
ZB_WF01_MODEL_ID=
ZB_WF02_MODEL_ID=
ZB_WF03_MODEL_ID=
```

BASE_URL 填集团 API 根（包括实际 /v1 等前缀），客户端追加 `/chat/completions`；NAME 为集团实际 model ID，分任务 ID 为空则使用默认。候选 DeepSeek-V4.1-Flash / Qwen3.8-27B 不自动当 ID 或视觉能力。官方依据见 docs/current/05 第9节。旧 haier_workflow 与 WORKFLOW_* 只保留兼容报错，不发请求。

文本官方客户端通过 MockTransport 验证，**尚未真实连接集团**；capabilities.model_api/material_multimodal/workflow_api 均 unavailable。WF02 真实图片客户端未开放，避免没有图像探针就声称多模态。mock 使用当前 S04 清单解析真实 PNG 字节，仍全程 is_simulated=true；默认 mock 将图像全部列 unresolved。

MinerU OCR 独立配置 ZB_MINERU_BASE_URL、ZB_MINERU_MODEL_ID、ZB_MINERU_API_KEY、ZB_MINERU_PROTOCOL、ZB_MINERU_TIMEOUT_SECONDS；按用户集团示例实现图像 chat 客户端 MinerUChatClient（mineru2_5），支持实际 Base64 PNG；S12 再验真实 OCR 文字与页/坐标映射，parser 当前仍不可用。Tesseract 保持原验证能力；MinerU 不替代 WF02 联合理解。

运行验证：

```sh
uv run --frozen --offline pytest tests/test_s05.py -q
```

jsonschema/httpx 为运行依赖。当前运行时从仓库 `docs/current/contracts/domain.schema.json` 加载 2.1.1 契约，打包部署须包含该文件；每次模型请求附本操作所需输出 schema。AIResult 由代码附 provider/is_simulated、模型/提示词/契约版本、运行 ID 和已交付图像指纹。只在内存准备视觉来源 ID 与引用映射，S07 才事务持久化。真实网络/模型语义未验证，未部署。

用户最新 curl 确认 BASE_URL 示例为 `https://modelapi-test.haier.net/model/v1`，文本示例 model 为 `DeepSeek-V4-Flash`，OCR 为 `mineru2_5`；配置仍为空占位，按实际服务填写。MinerU 使用 `ZB_MINERU_PROTOCOL=haier_chat`。这份集团图像 chat 示例优先于公开 MinerU 异步 API。`ZB_MODEL_JSON_MODE=false` 与示例一致，仍严格解析工作流 JSON；`ZB_MODEL_MAX_TOKENS` / `ZB_MINERU_MAX_TOKENS` 默认1024，截断拒绝。可选 `ZB_MODEL_ENABLE_THINKING=true` / `ZB_MODEL_REASONING_EFFORT=high` 对应示例扩展，需显式启用。两个客户端均以模拟 HTTP 验证，不代表集团真实连接已验收。

## S06 招标要求提取、修订与确认

当前 head=`0003_s06`；启动前运行 `uv run --frozen alembic upgrade head`。S01—S03 verified、S04 partial、S05/S06 implemented_mock；前文各阶段为历史说明，当前 worker 注册 parse 和 extract_requirements 两个处理器。无材料也可独立生成要求清单。真实集团模型未调用。

1. 创建项目、上传 source_kind=tender、POST files/{id}/parse，等待独立 worker 完成。
2. POST projects/{id}/requirement-extractions，JSON 包含 file_ids、当前 expected_input_revision，可选完整 scope；写接口带 Idempotency-Key。
3. 等待 job 后 GET projects/{id}/requirements，读取 items 和 extraction 的范围、模拟标记、覆盖及疑问。
4. PUT requirements/{id} 提交 expected_revision 和完整 candidate 创建新版本；POST projects/{id}/reviews 提交 target_kind=requirement、target_id、target_revision、expected_input_revision、decision、note。确认仅绑定当前内容，不是业务核验通过。
5. GET requirements 可用 include_history=true 回看历史；失败任务通过既有 retry 显式重试。旧任务不覆盖新请求/来源，发布后的重试不重复生成要求。

ZB_REQUIREMENT_BATCH_BLOCKS/CHARS 默认为8/16000，MERGE_BLOCKS/CHARS/CANDIDATES 默认为16/32000/16。超长单块明确失败；跨批合并超预算则保留候选和疑问。配置/提示词改变需新建任务。运行时仍需携带 domain.schema.json；用户本地 .env 不由脚本修改。

```sh
uv run --frozen pytest tests/test_s06.py -q
uv run --frozen python scripts/smoke_s06.py
```

smoke 在 var 下创建并清理独立库/存储，显式 mock、独立 API/worker、本机随机端口验证提取/确认幂等和 API 重启读取。没有接前端、导出、材料处理和核验业务。不同标题的语义跨章节归并及真实模型提取准确性待后续验收。

## S07 材料分类、人工修订与关系

当前迁移 head=`0004_s07`，先 `uv run --frozen alembic upgrade head`。独立 worker 新注册 extract_materials。上传并解析 source_kind=material 后，POST `/api/v1/projects/{id}/material-extractions`，JSON 为 file_ids/expected_input_revision/可选 scope；GET jobs 查询覆盖、模拟标记及疑问，GET `/projects/{id}/materials?include_history=true` 可看历史与未发布产物。

新增 POST `/materials/{id}/classification`、`/materials/{id}/corrections`、`/projects/{id}/material-groups`；请求及错误边界见 docs/current/03。三类操作均需幂等键和当前 input_revision，返回新材料及来源/依赖记录。组修订可传 supersedes_material_id；重复视图必须选组内 canonical，组成员变更后旧组失效，仍保留历史。修改使核验指针失效，重检状态明确未实现，不执行 S08/S09。

WF02 读真实 PNG 字节并按页对账；正式 visual_observation 与 manual_correction 来源可在既有文件详情回看。默认 mock 保持未知/图像 unresolved，任务明确失败且保留旧集合；显式测试适配生成的材料也仅 needs_review。current 表示当前目录版本，绝非业务证明可用。S07 不切换文件 active_state，替换操作仍留 S09。真实图像调用守卫保留，API key/本地 .env 不变，未接前端。

```sh
uv run --frozen pytest tests/test_s07.py -q
uv run --frozen python scripts/smoke_s07.py
```

smoke 仅本机随机端口、var/s07-smoke-* 独立库与 mock，验证 CLI worker 的未知/未看图结果不会发布当前材料、历史保留及 API 重启读取。正向语义由显式测试适配验证来源与人工操作；不是模型准确率验收。每批产物保守依赖整批来源，暂不做最小重检或模型调用缓存；mock 上限100图/50MB，真实限制待 S12 探针。


## S12 真实验收子集（2026-11-23 当前）

当前迁移head=`0005_job_uniques`；API/worker停下后先运行 `uv run --frozen alembic upgrade head`。修复jobs两条唯一约束同名，保留历史和幂等。前述阶段说明为历史记录，当前结果详见 docs/current/progress/S12.md。

真实文本、有序3图随机码/空白对照，以及三类模拟材料WF02已经通过；材料均needs_review。图像调用需要 `ZB_MODEL_CAPABILITY_FILE` 指向同部署的成功探针manifest，路径缺失/模型或端点改变会拒绝，不自动退纯文本。脚本 `scripts/accept_real_models.py controls` 生成真实证据；`materials` 对既有模拟材料跑实际解析/API/worker。均需后端真实配置且会调用模型，私有产物仅在ignored var/acceptance。默认格式重生成1次，仍严格校验JSON/schema/逻辑/引用。

整文件WF01在82/90批次后输出截断，未发布要求；MinerU漏字/截断，仍未启用其真实解析器，Tesseract保留。S12仍partial，未实现S08。证据与限制不可被mock测试通过替代。密钥只留本地.env，不粘贴到命令/报告。

### S12 引用与材料分批策略修复

真实WF01可设置 `ZB_WF01_REFERENCE_PROTOCOL=fragments_v1`：后端按冻结block生成带版本绑定键与精确offset的原文片段，模型只选片段键，内部schema拒绝自行写quote/offset。后端按不可变原文构造最终SourceRef，再做既有schema/来源/逻辑检查；没有近似匹配或规范化原文。完整blocks仍随输入提供，窗口只用于定位，不能拆断条件/all-any/例外。策略配置改变必须新任务，旧任务config hash不匹配即拒绝。

`ZB_MATERIAL_FILE_BATCHES=true` 将一个完整文件（保留所有页）作为WF02小批，逐批验证资产/文字/观察，再经整包版本与lease检查一次事务发布。失败不提交前序子批产物；unclassified仍是不完整。跨文件关系由人工确认，模型不自行归组。调用记录包含file_id及每个子调用run，视觉来源使用其实际子调用的provenance。

固定难批验收：`python scripts/accept_real_models.py hard-batch --retry-run ../var/acceptance/<original-tender-run> --batch-index 83`，只读取授权快照、无业务发布。输入目录必须在项目var/acceptance内。先验证固定难批再跑新整文件任务；不要伪改旧snapshot/config复用。真实材料连续复验使用 `materials`，真实空白/主体缺失/图文冲突反例用 `negatives`。两者期待值仅测试后检查，不输入模型。

`ZB_WF01_RECONCILE_PROTOCOL=selection_v1` 使用内部 `wf01.reconcile-selection.v1`：模型只选择既有候选键及all/any关系。后端复制已验证条件、属性、引用，仅重命名局部condition_key并保留原逻辑子树；每个候选恰好出现一次。全部公共与跨章节保留校验继续执行。此模式改变配置hash，必须新任务；固定合并探针为 `hard-merge --retry-run ../var/acceptance/<failed-full-run>`。

`ZB_WF02_REFERENCE_PROTOCOL=fragments_v1` 对文字来源启用同一精确片段协议，视觉引用仍是visual_refs。`ZB_MATERIAL_COVERAGE_RETRIES=1` 仅允许一次由模型重审有效部分结果；无法改善就保留部分状态，不自动补块。`materials-repeat` 在固定配置下顺序跑3轮、保存全部结果，`negatives` 验实际图像反例。

最新迁移head=`0006_supplement_uniques`，追加修复supplement_operations同类唯一约束命名碰撞，旧记录和两条唯一规则均保留。


2026-11-23 兼容细化补充：`ZB_REQUIREMENT_REUSE_COMPATIBLE=false`为默认值。显式启用后，仅同配置、同完整来源/上下文/范围/批次依赖的当前已发布结果可复用，真实新快照与producer/dependency hash均保留。完整检查点重验，未完整批次整批重读；retain_valid_conditions_v1保留原有效条件、疑问与逻辑，只添加引用旧unresolved块的候选。覆盖并集不等于业务语义完整，分歧保留人工疑问；变更来源或配置不能复用。当前真实运行711/713块、186条待复核要求，complete=false；详见progress/S12.md。


## 2026-11-23 S08 实现增补

S08已实现持久核验任务、完整快照/规则/WF03建议/后置约束、原子矩阵发布及确切check复核。POST verifications要求当前已确认要求，S08仅接受整次范围，局部recheck留S09；GET checks由服务端返回result与action_only、validity、review_state、引用和provenance，输入变化的旧范围保守标stale。原要求提取complete=false与unresolved持续显示，不声明全项目无遗漏。待编制响应/未来履约/待澄清不当作supported或资格失败；确认只改变复核信息。0007_s08追加最新任务指针和不可变结果诊断，不改历史。

真实集团WF03已在原初四项模拟要求/三份needs_review材料上接通，四项全部needs_review，integrated限定子集；不是业务准确率或完整闭环验收。日期/年度/金额只比较明确单位和已知基准，未知字段不猜映射；跨独立证据单位不能拼接同项目all证明，any保留完整替代路径。同名自然语言类型匹配不可靠时保留全目录待复核，不误判missing。详细文件、命令、运行证据、确定性边界测试及限制见docs/current/progress/S08.md。
