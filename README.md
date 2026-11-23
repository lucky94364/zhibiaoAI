# 智标 AI：招标要求与材料核验助手

当前版本：MVP 开发基线 V2.1，2026-11-19 修订。参赛方向：AI＋业务流程再造。

用户输入招标文件与分类或混放材料，系统独立输出供应商/商务要求清单，再逐项核验证据；补材后只重新处理变更文件和受影响要求，输出匹配材料与问题报告。证明核对、待响应、未来履约分开处理。

2026-11-20 确认材料链路采用多模态模型联合“页面图像＋OCR/原生文字＋业务提示词”，分类、字段和视觉观察均保留来源；程序做覆盖与规则检查，歧义交人工。集团真实图片协议与三类模拟材料已完成限定接入验证，业务准确率及完整闭环仍未验收。

**开发从 [docs/current/README.md](docs/current/README.md) 开始。**2026-11-23 决策：三条 AI 工作流在项目代码内编排，通过可替换适配层调用集团私有模型 API；按模型官方协议替换 base_url。不再使用集团 Agent 平台。

## 当前项目状态

S01—S03 已验证。S04 已实现真实 PDF/PNG 解析、Tesseract OCR、页面来源与合成 DOCX 冻结预览；公开 DOC/实际业务 DOCX 尚未验收，阶段状态 partial。可按 frontend/backend README 启动，证据见 docs/current/progress/S04.md。S05 AI port、mock、校验及官方 Chat Completions 文本客户端已实现，结构反例已验证；集团真实文本、多图探针及三材料WF02已通过，MinerU保真/完整性未通过。S06 要求提取、修订与确认后端已实现，真实整文件发布186条待复核要求，711/713块覆盖，状态 integrated（限定子集）；S07 材料提取、来源持久化、人工分类/修订/归组后端已实现并通过 mock 验证；S05/S06/S07为integrated限定子集，S12为partial；S08已完成限定真实接入，S09/S11/S13/S14未启动，完整业务闭环未完成。

另有单独授权的前端模拟原型，不代表完整 S10 或后端业务已完成。当前 P0 按阶段实现；P1 标注 PDF/响应录入、P2 原生 Word 回写均保留设计，未实现。售前标注与样本使用见 [标注和数据集规范](docs/current/10_招标要求标注与数据集使用规范.md)。

```text
frontend/       React＋TypeScript 工作台
backend/        Python/FastAPI 业务、文件、任务和 AI 适配
docs/current/   最新开发文档、契约、阶段任务与验收
docs/history/   历史记录和整理前入口备份
docs/           原有资料保留原位
var/            后续运行数据，不纳入版本库
```

## 交给 AI 开发

使用 [分阶段开发模板](docs/current/07_AI分步开发与执行提示.md)，检查代码与进度后从当前未完成阶段执行，S07 交付见 docs/current/progress/S07.md，后续阶段仅在授权后执行。每阶段需要实际实现、验证并记录进度；mock、真实 OCR 和真实 AI 接入分别验收。

目录规范见 [架构](docs/current/01_系统架构与目录规范.md)，配置约定见 [.env.example](.env.example)，协作规则见 [AGENTS.md](AGENTS.md)。

## 文档与样本

- [统一文档导航](docs/README.md)：原始依据、历史版本和可复用材料。
- [当前数据及 API 契约](docs/current/contracts/README.md)：后续前后端按此实现，旧契约保留作参考。
- [已有模拟材料](docs/group_platform_materials_v1/samples/manifest.json)：真实 PDF/图片输入及补材顺序。
- [旧交互原型](docs/ui_workflow_demo/README.md)：仅用于布局与交互参考，含历史范围和模拟结果。

原有文件没有删除或移动。整理前项目 README 已备份，保留校验见 [history](docs/history/README.md)。

## 2026-11-23 当前真实接入状态

S05/S06/S07 为 integrated 的限定子集，S12 为 partial：真实文本、有序三图/随机码/空白对照及三类模拟材料WF02成功，材料仍待复核；MinerU存在漏字/截断或参数拒绝，解析器未启用。S06实际发布186条待复核要求，711/713块processed、2块unresolved，complete=false；非整文件完整覆盖或准确率验收，结果以 docs/current/progress/S12.md 为准。S08已完成限定真实接入，S09/S11/S13/S14未启动，S10仅独立模拟原型；完整业务闭环未完成。历史“未调用/未联通”说明保留为当时记录，本节为当前状态。


2026-11-23 最新授权与状态：用户允许保留不影响判断安全的未跑通案例，按阶段继续。S08本次已实现后端核验/矩阵/复核与真实WF03限定子集（四项模拟要求全部needs_review），不表示业务准确率或闭环完成；详见docs/current/progress/S08.md。S04/S12仍partial，S06既有覆盖缺口/MinerU限制保留，本次不扩展S09/S10，不自行提交或部署。
