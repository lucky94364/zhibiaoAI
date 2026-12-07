# 前端工作台

面向投标经办人的材料核验工作台。前端只展示业务上可理解、可行动的信息；编号、版本号、JSON、任务诊断、模型与存储细节留在后端和开发记录中，不作为界面文案。

## 技术栈与入口

- React 19 + TypeScript（`strict`）+ Vite 7 + Ant Design 5 + react-router-dom 7。
- 开发地址 `http://127.0.0.1:5173`，固定端口；`/api` 代理到 `http://127.0.0.1:8000`。
- 路由：`/projects` 项目首页；`/projects/:id/overview` 概览；`/requirements` 招标要求；`/materials` 材料库；`/classification` 材料对照；`/checks` 核验结果；`/evidence` 业绩证据；`/records` 处理记录。
- 除项目首页外，项目页共享项目抬头、页签和项目设置抽屉。

```sh
cd frontend
npm ci
npm run dev
npm run typecheck
npm run build
npm run preview
```

可在 `frontend/.env.local` 配置公开的 `VITE_API_BASE_URL`（默认 `/api/v1`）；跨域地址需与后端 CORS 匹配。前端不读取根 `.env`，不放密钥。生产构建需要托管端配置 `/api` 反向代理和 SPA 路由回退，本阶段未部署。

## 代码结构

- `src/app/App.tsx`：应用外壳、主题、顶栏与路由。
- `src/api/client.ts`、`types.ts`：请求、幂等键、错误结构和契约类型。
- `src/features/workbench/Workspace.tsx`：项目级数据读取、页签和项目设置。
- 各页面组件：`Projects`、`Overview`、`TenderIntake`、`Requirements`、`Materials`、`MaterialClassification`、`Checks`、`EvidenceManifest`、`Tasks`、`Source`、`Supplement`。
- `src/features/workbench/presentation.tsx`：**唯一展示词典**。状态、领域、业务影响、处理方式、事实信息、时间、页码、任务阶段和错误都先在这里翻译成业务中文。
- `src/features/workbench/shared.tsx`：共享状态徽标、来源引用、项目数据上下文和写操作提示。
- `src/features/workbench/workbench.css`：工作台样式（含窄屏布局）。

## 展示约定

1. 不直接渲染后端 ID、`revision`、`input_revision`、`binding_kind`、`pins`、`sha256`、provider 名称、任务字段名或原始 JSON。
2. 状态必须分开表达：业务结论（支持 / 不支持 / 待确认）、材料有效性（当前 / 过期）、人工复核（未复核 / 已复核）和任务状态（处理中 / 完成 / 失败）不能合成一个“通过率”。
3. `needs_review` 不等于支持；解析失败不等于材料缺失；未知的主体、日期、金额不补默认值。
4. 模拟 AI 结果、待复核、未定位页码、材料缺口必须显式可见；没有可靠页码时显示“没有定位到对应页面”，不编造引用。
5. 内部说明统一经 `userNotes()` / `userText()` 过滤，并把“本批”“兄弟项目模板项”等开发说法换成业务表述；未知技术原因用业务化兜底文案，例如“文件没有成功识别，可以换一份清晰的文件再试”。
6. 多条审查项共享的同一疑问只汇总一次；没有相关材料、目录材料被排除、尚未上传三种情况分别说明，不合并成“缺少材料”。
7. 新增枚举或字段时，先在 `presentation.tsx` 增加词条和兜底，再在页面使用；不要在各页面散落 `if (status === "...")` 文案。
8. 来源引用统一用 `References` 组件，按文件与页码去重；超出首批时折叠为“还有 N 处”。
9. 金额按人民币展示（`¥1,234,567.00`），日期按项目时区展示；无值显示“未设置/待补充”，不显示空信息或 `--`。
10. 桌面是主场景，窄屏只保证基本浏览与复核；新增页面需检查 390px 下无横向溢出。

## 当前限制

- S10 为 integrated（限定真实 API 工作台），不是完整业务闭环；核验结果仍可能全部为“需要人工复核”。
- 没有 S11 导出/材料包入口，页面不放假下载按钮。
- 材料识别、OCR、AI 能力受后端真实配置约束；模拟模式有全局提示。
- 生产构建仍有单包体积提示（Ant Design 单包），后续可按路由拆包；不影响当前功能验证。

## 不要用 Live Server 打开

`frontend/index.html` 是 Vite 入口，必须通过 `npm run dev`（5173）访问。VS Code Live Server 会在页面注入 `reload.js`，尝试连接 `ws://127.0.0.1:5500/.../ws`；它既不执行 Vite 的 TSX/HMR 转换，也没有 `/api` 代理，因此页面会空白且控制台出现该 WebSocket 报错。遇到时关闭 5500 的 Live Server 标签，必要时禁用 Live Server 扩展，重新打开 `http://127.0.0.1:5173/projects`。
