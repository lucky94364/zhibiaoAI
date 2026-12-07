# 智标 AI · 项目汇报幻灯片（LaTeX Beamer）

面向“2026 校园创客 AI 挑战赛 · 赛道二 AI＋业务流程再造”的项目汇报幻灯片。
**本目录是独立交付物**，不改动仓库里的 `frontend/`、`backend/`、`docs/`、`var/` 等原有内容。

- 成品：`build/main.pdf`（35 页 PDF = 32 张幻灯片，含 `\pause` 分步展开的中间页）；目录根下另有一份同内容的快照 `智标AI-项目汇报-第一版.pdf`，方便直接分发。
- 版式：16:9（页面 160mm × 90mm），XeLaTeX + beamer + ctex + tcolorbox + TikZ
- 事实来源：`research/facts.md`、`research/facts.json`（数字与口径的唯一来源，改稿前先读）

## 1. 快速开始

依赖：TeX Live 2025（需 `xelatex`）、macOS 系统字体 `PingFang SC` / `Avenir Next` / `DIN Alternate` / `Maple Mono NF CN`。

```bash
cd competition_ppt
make            # 两遍 xelatex：第二遍才能算对页眉/页脚的总页数
make once       # 只编一遍，用于快速看排版错误
make clean      # 清空 build/（会同时删掉渲染出的预览图）
open build/main.pdf
```

- 编译日志：`build/run1.log`、`build/run2.log`。
- **必须编两遍**：第一遍页脚显示的总页数、`LastFrame` 标签还不准。
- 排版自检：`grep -c "Overfull" build/run2.log`，当前仅剩 ≤3pt 的告警（肉眼不可见）。
- 单页预览：`pdftoppm -png -r 110 -f 19 -l 19 build/main.pdf build/pg`。

## 2. 目录结构

```
competition_ppt/
├── main.tex                  # 入口：宏包、元信息、按顺序 \input 各章
├── Makefile                  # make / make once / make clean
├── theme/
│   ├── palette.sty           # 颜色与字号体系（海尔蓝 #005EB8 为唯一主色）
│   └── zhibiao.sty           # 版式与组件：页眉页脚、分节页、卡片、截图、五态标签……
├── sections/                 # 正文，一章一个文件，便于替换与协作
│   ├── 00_opening.tex        # 封面 + 汇报路线（对齐评分标尺）
│   ├── 01_pain.tex           # 01 痛点与判断（A 创新性 / B 业务价值）
│   ├── 02_solution.tex       # 02 方案与创新（A）
│   ├── 03_technology.tex     # 03 技术与 AI（C）
│   ├── 04_value.tex          # 04 验证与价值（B / D）
│   ├── 05_team.tex           # 05 团队与过程（D）
│   └── 06_closing.tex        # 06 演示与收束（E）+ 结束页 + 致谢
├── assets/
│   ├── logos/                # 海尔 / 海纳云标识（官方素材 + 说明）
│   ├── screenshots/          # 系统真实截图（01–08）+ manifest.json
│   ├── diagrams/             # 预留：需要替换的架构图 / 流程图
│   ├── icons/                # 预留：需要替换的图标
│   └── fonts/                # 预留：如需内嵌字体放这里
├── tools/
│   └── capture_screenshots.mjs   # 用无头 Chrome 重截系统界面的脚本
├── research/
│   ├── facts.md / facts.json     # 已核口径、数字、禁止话术
└── build/                    # 生成物（PDF、日志、预览图），可整体删除
```

## 3. 幻灯片地图（32 张）

| 页 | 内容 | 评分对应 |
|---|---|---|
| 1 | 封面：品牌 / 标题 / 证据链五段式 | — |
| 2 | 汇报路线 + 评分权重（A20 / B25 / C20 / D15 / E20） | 全章 |
| 3 | 分节：01 痛点与判断 | A / B |
| 4–5 | 三个被“AI 读标”弄错的判断（分步展开） | A |
| 6 | 八步闭环，今天能演示到第 7 步 | A / B |
| 7 | 四个断点，决定这是“流程再造” | A / B |
| 8 | 同一问题，两种回答方式 | A / B |
| 9 | 四个维度对比：文档问答 vs 证据核验 | A |
| 10 | 分节：02 方案与创新 | A |
| 11–12 | 三道关键判断（先分类再核验） | A |
| 13 | 来源即证据：五态核验 + AI 与人做什么 | A / C |
| 14–15 | 局部重检：补一份材料只动受影响项（分步展开） | C |
| 16 | 人机边界：AI 提议 / 程序校验 / 人确认 / 系统留痕 | A / C |
| 17 | 分节：03 技术与 AI | C |
| 18 | 系统架构：三层工作台 + 三条 AI 工作流 | C |
| 19 | WF01 读标：1553 块 → 170 条待复核（真实整文件运行） | C |
| 20 | WF02 材料理解：47 份材料 → 57 个 current 单元 | C |
| 21 | WF03 逐项核验：五态结论 + 逻辑树 + 证据引用 | C |
| 22 | 前端三视图：项目 / 要求 / 来源抽屉 | C |
| 23 | 分节：04 验证与价值 | B / D |
| 24 | 真实跑出来的数 + 能证明 / 不能证明 | B |
| 25 | 反例与程序守卫（三类真实失败样本） | B / C |
| 26 | c02 证据清单原型：从清单项到材料节点 | B |
| 27 | 价值框架：省时间 / 降漏项 / 可交代（待真实基线） | B |
| 28 | 分节：05 团队与过程 | D |
| 29 | 八个岗位与交付链（只写岗位，不写姓名） | D |
| 30 | 协作机制与过程留痕 + 诚实缺口 | D |
| 31 | 分节：06 演示与收束 | E |
| 32 | 现场演示路线（五个动作） | E |
| 33 | 对照评分标尺：哪里有证据、哪里还缺 | E |
| 34 | 结束页：把“读标”变成一条可核验的链路 | E |
| 35 | 致谢与待补材料 | E |

## 4. 每页统一版式

- **页眉**：章节号与章节名 + 右侧 `进度 n/6` 进度条；正文页另有 `KICKER · 一句话摘要` 小标签。
- **页脚**：左 `2026 校园创客 AI 挑战赛 · 赛道二 AI＋业务流程再造`，中 `智标 AI`，右 `海纳云产业`，右下 `NO. 页码 / 总页数`。
- 分节页、封面、结束页为深色页：不显示页眉，但保留极简页脚——左下 `智标 AI · 海纳云产业（海尔集团）`、右下 `NO. 页码 / 总页数`（封面除外）。
- 组件在 `theme/zhibiao.sty`：`\zbpcard`、`\zbcardplain`、`\zbiconbox`、`\zbstat`、`\zbshot`、`\zbbrowser`、`\zbchip`、`\zbstate`、`\zbkicker`、`\zbc` 等；颜色/字号宏在 `theme/palette.sty`。

## 5. 素材替换指南

### 5.1 标识（`assets/logos/`）

| 用途 | 文件 | 说明 |
|---|---|---|
| 封面海尔标识（白） | `haier_logo_white.png` | 官方素材，直接用 |
| 深色页 / 页脚 | `haier_logo_blue.png` | 蓝色版 |
| 海纳云（浅底） | `haina_logo_dark.png` | 由官方橙色版转深色，适配浅底；**如需严格品牌色请替换为官方深色素材** |
| 海纳云（深底） | `haina_logo_official_white.png` | 官方白色版 |
| 官方原始素材 | `haina_logo_official_orange*.png` | 保留原样，未修改 |
| 备选（非官方） | `haina_logo_haierblue_optional.png` | 按海尔蓝重着色，仅备选 |

替换规则：同名覆盖即可，无需改 `.tex`；`\zbHainaLogo` / `\zbHainaLogoDark` 会在文件缺失时自动降级为文字。来源与版权说明见 `assets/logos/SOURCES.md`。

### 5.2 系统截图（`assets/screenshots/`）

| 文件 | 页面 | 用在哪一页 |
|---|---|---|
| `01_projects.png` | 项目工作区 | P32 演示起点 |
| `02_requirements.png` | 要求清单 | P19/P22（见 manifest） |
| `03_materials.png` | 文件与材料 | P20 |
| `04_evidence_manifest.png` | c02 证据清单 | P26 |
| `05_material_classification.png` | 材料归类 | 备用 |
| `06_checks.png` | 核验矩阵 | P21（图注已注明：示意项目，主项目矩阵为空） |
| `07_tasks.png` | 任务记录 | P32 说明、备用 |
| `08_source_drawer.png` | 来源抽屉 | P22 |

- 截图规格：3360×2100（`deviceScaleFactor=2`），16:10，浅色主题、浏览器缩放 100%。
- 重截：先启动前后端（`http://127.0.0.1:5173` / `:8000`），再执行
  `node tools/capture_screenshots.mjs`（只需要读接口，脚本内全部为 GET/只读页面操作）。
- **替换原则**：不要 P 图、不要拼接不存在的状态；界面上是“待复核”就保留“待复核”。截图里出现的 run ID、数量必须与 `research/facts.md` 一致。

## 6. 当前占位 / 待补内容（第二版前需要用户提供）

1. **汇报人姓名**：`main.tex` 中 `\zbPresenter`（封面左下与结束页副标题）。
2. **团队真实姓名、分工与工时**：P29/P30 目前只写“八类岗位”，没有姓名、工时、贡献占比、会议纪要；P30 已用红字注明“诚实缺口”。
3. **成员照片 / 团队合影授权**：暂未使用任何人像素材。
4. **业务方签字验收 / 客户材料**：未使用，避免虚构业务背书。
5. **人工 vs 系统基线测试数据**：P27 只给指标框架，未给提效比例。
6. **赛事官方名称与赛道口径**：当前写“2026 校园创客 AI 挑战赛 · 赛道二 AI＋业务流程再造”，如官方名称不同，改 `main.tex` 的 `\zbCompetition` / `\zbTrack` 与各页页脚即可。
7. **现场演示录屏**：P32 目前用截图 + 五个动作清单；如有录屏可替换为二维码/静帧。
8. **海纳云品牌色确认**：浅底用的是深色化标识（`haina_logo_dark.png`），如需严格规范请提供官方深底/浅底素材。

## 7. 真实性口径（比排版更重要）

本项目对外材料必须区分四类信息，幻灯片里用标签/文字明确标注，不能混说：

| 标签 | 含义 | 例 |
|---|---|---|
| 真实运行 | 有真实 run ID / 日志支撑的一次运行 | WF01 整文件 793.10 s、1553 块、170 条待复核 |
| 程序边界 | 只证明程序行为（测试、校验、幂等） | 265 passed / 1 skipped；文档 39 篇 / 103 链接 / 82 schema / 451 引用校验 |
| 模拟 / 示意 | 模拟材料、模拟要求、只读原型 | WF03 四项模拟要求全 `needs_review`；c02 原型“按原文预计 5/6” |
| 待实测 / 待补 | 尚未执行或尚未获得授权 | 人工基线、业务方验收、S11 导出、用户最终决定 |

已明确的“不要说”清单见 `research/facts.md` 末尾：不说“完整业务闭环”、不说准确率/覆盖率、不说提效百分比、不把小样本历史跑（186/79 条）与整文件跑对比、不把模拟当真实。

## 8. 改稿流程建议

1. 先改 `theme/palette.sty` / `theme/zhibiao.sty`（全局样式），再改 `sections/*.tex`（单页内容）。
2. 数字或口径有变化 → 先更新 `research/facts.md`，再同步所有页面（避免同一数字多处不一致）。
3. `make` 后检查：`grep -c "Overfull" build/run2.log`、抽看 `build/pg-*.png`。
4. 分步动画用 `\pause`；新增页后页脚总页数会自动更新，但**必须编两遍**。
5. 页面高度只有 90mm，正文区约 4.6cm；加内容优先“删一句、换一行”，不要靠缩小字号硬塞（`\zbtiny` 已是 6.4pt 下限）。

## 9. 已知限制

- 字体依赖 macOS：换到 Windows/Linux 编译需替换 `main.tex` 里的字体名（`PingFang SC`、`Avenir Next`、`DIN Alternate`、`Maple Mono NF CN`）。
- 无内嵌视频/录屏；演示靠截图 + 现场操作。
- P21 的核验矩阵截图来自备用项目（主项目矩阵为空），图注已如实说明。
- 个人贡献页（评分 D 的“个人贡献”）目前为空，等团队提供真实材料后补；这是**有意留白**，不是遗漏。
