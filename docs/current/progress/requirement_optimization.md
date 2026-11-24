# 招标直接提取与性能优化（2026-11-24）

范围：用户授权优先优化“上传招标文件→要求提取”，不推进S11。开发期截止时间可选，仅展示，不按系统当前时间限制上传、提取或核对。主体/负责人未配置保留null；涉及未知上下文的条件不默认支持。

## 已实现

- 首页直接选择招标文件，自动创建以文件名命名的草稿项目；后端持久衔接解析→提取。GET不触发模型，刷新/离页恢复；失败明确恢复。高级设置可选，普通入口无需JSON或ISO日期。
- `tender_intakes.py`在现有项目操作账本记录阶段，以固定幂等键衔接；无数据库迁移，不重写历史任务/材料。worker串行推进。失败不会自动反复调用模型。
- `requirement_planner.py` semantic_v2.2：按原段落/页面/表格边界与预算装批；完整保留原块，不做近似OCR去重，不把未读块标processed。本输入1553块/82645字，195批→21批是规划对比，不能单独作为耗时提速证据。
- `requirement_execution.py`最多2个独立模型读批次并发；主线程串行写检查点。全局lease/来源/版本守卫、一次事务发布保留；失败停止新派发、保存已验证的乱序完成检查点，显式重试复用同一计划。格式/输出超限有界按整块拆分，不截断原文。
- `CompactRequirementReferences`仅在模型通信中使用B/F短键；完整文字不变，解码回不可变正式block_id及精确原文切片。未知短键拒绝。原始坐标/版本仍保存在快照，公开引用协议不变。
- 格式错误反馈包含小型枚举的合法值，模型重新生成并重新严格校验，服务端不自动替换分类/条件/逻辑。
- 保留精确legacy契约 `domain.s10_legacy.schema.json`，旧s06.1配置指纹实测一致；旧失败任务/40批检查点保留，不迁移为新策略。新入口显式选semantic_v2，不取消或改写旧任务。
- 新任务同一提取意图合并；不同意图在已有提取运行时明确拒绝，防止重复点击使旧任务过期。新的故障测试仍直接注入较新generation检查底层迟到发布守卫。
- Word原生段落无可靠页码时，界面明确锚点与摘录核对；预览页不冒充引用所在页。

## 真实验证与限制

原任务JOB-5ad5bedd-478d-4a99-b29b-48ac866a223d已自行失败：40/195批后第41批三次逻辑校验失败，未发布；没有取消或改写原任务。隔离副本 `var/acceptance/requirement-opt-v2` 保存原文件/解析与历史；整文件测试不读金标准/参考投标成品。

第一版代表性探针：两批134.58s/168.99s成功，一批618.35s因category枚举混用三次失败；真实合并3.41s成功。失败记录保留。短键及明确枚举反馈后，两批163.52s/583.93s成功，另有真实合并探针。这说明较大批次仍可能慢，不能承诺瞬时或固定倍数提速。

一次整文件真实验收已结束：JOB-58200526-e28c-41da-9774-37be3b2d7459 succeeded，793.10秒（13分13秒），21批，170条待复核要求，1541/1553 processed、12 unresolved，complete=false，已发布到隔离库；37个已返回provider_run_id（含格式重生成），23个成功提取模型子调用及4个成功合并调用。提取772.12秒，合并20.39秒。旧任务执行1822.57秒后失败，40个有效检查点覆盖320块；旧全文件未完成，因此不宣称精确整文件倍数。最终状态、请求数、耗时与覆盖见 [实时生成的脱敏索引](requirement_optimization_real_runs.json)。未完成前不记为性能verified；即使处理成功，也不等于业务准确率或完整覆盖。

217项全量程序边界回归通过（139.92s）；短键新增回归70项通过（33.54s）。最终全量218 passed（153.58s，1条既有依赖提示）；前端类型检查与构建通过，保留约1.18MB单包体积提示。浏览器工具曾出现文件选择超时/会话重置，后端未收到该次文件；不能据此声称已完成浏览器上传到结果E2E。首页截图保留在var/acceptance/requirement-opt-v2/screenshots。

## 运行与用户入口

本地现有验收库 API8000 / 前端5173，独立worker：

```sh
backend/.venv/bin/python backend/scripts/serve_s10.py api
backend/.venv/bin/python backend/scripts/serve_s10.py worker
cd frontend
npm run dev
```

进入 `/projects`，直接选择招标文件并提取，无需填写主体/负责人/时间。运行时不会自动重试失败任务。旧任务要显式恢复才重试，策略不会自动升级。

隔离性能验收与索引：

```sh
backend/.venv/bin/python backend/scripts/accept_requirement_optimization.py prepare
backend/.venv/bin/python backend/scripts/accept_requirement_optimization.py probe
backend/.venv/bin/python backend/scripts/accept_requirement_optimization.py probe-compact
backend/.venv/bin/python backend/scripts/accept_requirement_optimization.py run
backend/.venv/bin/python backend/scripts/report_requirement_optimization.py
```

存在的副本/探针/整文件记录拒绝覆盖，命令按实际进度运行。密钥仅后端.env；原始回复与运行数据留在忽略的var。既有S04/S12 partial、MinerU、711/713等历史限制保持。性能整文件限定真实验收已完成；12块覆盖缺口与浏览器E2E工具故障保留，本增量整体仍为partial。

调用统计采用可核对的provider_run_id去重数，含格式失败的已返回run；没有run_id的连接/HTTP重试不在此计数内，不伪装为精确传输次数。

最终程序验证：218 passed（153.58s），TypeScript/build、文档/契约及diff检查通过。当前本地入口 http://127.0.0.1:5173/projects；API8000及独立worker已启动，旧任务不自动重试。性能验收产物仍在隔离库，不替换用户原项目的历史清单。


2026-11-24 用户验收收尾：真实小文件浏览器上传→自动解析/提取→原文通过，19/19块、4条待复核；刷新/离页/API重启和原键HTTP重放不重复任务。修复上传参数顺序、advance_error恢复与版本确认、终态/耗时文案和未知上下文后置守卫。26项定向回归及构建通过。整文件仍12块缺口，售后评分any连接语义存在人工核查项，仍partial。详见[用户操作及抽查记录](tender_acceptance.md)。


## 2026-11-24 Configurable batch concurrency

Default WF01 semantic_v2 batch concurrency is now 4, configurable by ZB_REQUIREMENT_SEMANTIC_CONCURRENCY (integer 1-16). Backend defaults, .env.example and local .env were updated. Task claiming remains serial; only independent model batch reads overlap, with serial checkpoints and guarded final publication. Legacy serial plans are unchanged.

Validation: 12 targeted tests passed (5.44s, one existing dependency warning), including observed deterministic read peaks of 1 and 4, exactly-once publication, range bounds and checkpoint retry. This is program-boundary validation, not a real-provider 4-way throughput test. The historical 793.10-second run remains 2-way evidence.

The previously active job finished before activation. After checking zero queued/running tasks, local API and worker were restarted with concurrency 4. Existing task snapshots were not changed. New semantic_v2 requests use the new configuration; old retries still require their original settings/hash. Inspect performance.concurrency or plan.budgets.concurrency to audit a task's actual setting.

## 指挥最终复核（2026-11-24）

复核直接上传、恢复版本确认、短键引用、预算规划与并发检查点，核对真实小文件浏览器E2E和整文件记录。另修复确认后并发编辑可能重新采用新版本的恢复窗口：严格保留用户确认版本，后续变化由正式请求版本守卫拒绝；新增并发回归。性能793.10秒为2并发历史实测，当前默认4并发尚无同等真实吞吐实测，不作倍数承诺。12块未解决与售后评分any语义问题继续显式待复核，不把本次提交视为业务准确率通过。用户要求本地提交后讨论优化，本轮不下发S11或新开发任务。

指挥独立复验：全量224 passed、1条既有依赖提示（147.80s）；含新增并发恢复场景的优化专项13 passed（5.54s）；TypeScript/生产构建、文档/契约/历史哈希和diff检查通过。未重复全文件模型调用；浏览器真实验证证据以tender_acceptance.md为准。
