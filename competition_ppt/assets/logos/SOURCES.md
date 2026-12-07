# 品牌标识资源说明（SOURCES.md）

- **采集日期**：2026-12-06（Asia/Shanghai）
- **交付目录**：`competition_ppt/assets/logos/`
- **使用场景**：2026 校园创客 AI 挑战赛 · 赛道二「AI＋业务流程再造」· 智标 AI 路演 PPT（LaTeX Beamer，16:9，160mm×90mm）
- **结论**：海尔集团与海纳云两方**官方标识均已获取**（透明 PNG），**未使用占位方案**。海纳云官方标识为橙色系（非海尔蓝），同时提供官方反白版，并额外给出一版可选的海尔蓝改色（非官方，见 §4）。

---

## 1. 文件清单与建议用法

> 所有文件均为 **RGBA 透明底、无水印、无背景杂物**；「浅底」= 白/浅灰/浅蓝页面，「深底」= 深蓝/深色封面与章节页。
> 「建议最小宽度」指在 160mm×90mm 版面中，为保证清晰（约 ≥300dpi 效果）不应小于的显示宽度。

| 文件 | 像素尺寸 | 版本 | 背景 | 建议最小显示宽度 | 来源/派生 |
|---|---|---|---|---|---|
| `haier_logo.png` | 660×200 | **默认入口**：海尔「Haier」字标 · 官方蓝 | 浅底 / 白底 | ≥ 22 mm | ≡ `haier_logo_blue.png`（字节一致，md5 `fad23317…`） |
| `haier_logo_blue.png` | 660×200 | 海尔「Haier」字标 · 官方蓝 | 浅底 / 白底 | ≥ 22 mm | **官方原图**（集团官网页眉资源，未改动） |
| `haier_logo_white.png` | 660×200 | 海尔字标 · 反白 | 深底 | ≥ 22 mm | 派生：官方蓝色版反白（仅替换颜色，保留 alpha 与字形） |
| `haier_logo_blue_2x.png` | 1320×400 | 同上，2× 插值放大 | 浅底 | ≥ 45 mm（大图/印刷） | 派生：Lanczos 2× 插值，**不新增信息** |
| `haier_logo_white_2x.png` | 1320×400 | 反白 2× 插值 | 深底 | ≥ 45 mm（大图/印刷） | 派生：同上 |
| `haier_group_lockup_blue.png` | 432×195 | 集团组合标：Haier ＋「以无界生态共创无限可能」 | 浅底 | ≥ 30 mm | **官方原图**（2026 集团官网版） |
| `haier_group_lockup_white.png` | 432×195 | 集团组合标 · 官方反白 | 深底 | ≥ 30 mm | **官方原图**（勿自行反色，官方已有反白版） |
| `haina_logo.png` | 367×88 | **默认入口**：海纳云标识 · 官方品牌橙 `#FF6400` | 浅底 | ≥ 14 mm | ≡ `haina_logo_official_orange.png`（字节一致，md5 `6b1c7d3d…`） |
| `haina_logo_official_orange.png` | 367×88 | 海纳云标识 · 官方品牌橙 `#FF6400` | 浅底 | ≥ 14 mm | **官方原图**（海纳云官网页眉 sprite 拆分，未改动） |
| `haina_logo_official_white.png` | 367×88 | 海纳云标识 · 官方反白 | 深底 | ≥ 14 mm | **官方原图**（同一 sprite 官方反白层） |
| `haina_logo_official_orange_3x.png` | 1101×264 | 官方橙 3× 插值 | 浅底 | ≥ 42 mm（大图） | 派生：Lanczos 3× 插值 |
| `haina_logo_official_white_3x.png` | 1101×264 | 官方反白 3× 插值 | 深底 | ≥ 42 mm（大图） | 派生：同上 |
| `haina_logo_haierblue_optional.png` | 367×88 | 海纳云标识 · **非官方改色**为海尔蓝 `#005EB8` | 浅底 | ≥ 14 mm | 派生：仅当需要与海尔蓝主题统一时选用；正式场合建议用官方橙 |
| `haina_logo_dark.png` | 367×88 | ≡ `haina_logo_official_orange.png`（字节一致） | **浅底用** | ≥ 14 mm | 命名适配（任务约定 `haina_logo_dark` 用于浅底） |
| `haina_logo_light.png` | 367×88 | ≡ `haina_logo_official_white.png`（字节一致） | **深底用** | ≥ 14 mm | 命名适配（任务约定 `haina_logo_light` 用于深底） |
| `LOGO_CONTACT_SHEET.png` | 1280×3088 | 自检对照表：每个文件在浅底 `#FBFDFF` 与深底 `#06182A` 上的实际效果 | — | — | 本次制作的验收辅助图（非 PPT 素材） |

**命名约定说明**
- **默认入口**：`haier_logo.png`（= 官方蓝字标）、`haina_logo.png`（= 官方橙标识）方便模板按最短文件名直接引用；浅底/深底差异仍建议按上表显式选用 `*_white` / `*_light` 等文件。
- `haina_logo_dark` = 标识本身偏深/彩色、放在**浅底**上使用；`haina_logo_light` = 标识本身为白/浅色、放在**深底**上使用。二者与 `haina_logo_official_*` 为同一文件的冗余副本，便于模板按约定文件名直接引用。
- 目录内共 **15 个图形文件**（其中 3 组为字节级副本：`haier_logo.png`≡`haier_logo_blue.png`、`haina_logo.png`≡`haina_logo_dark.png`≡`haina_logo_official_orange.png`、`haina_logo_light.png`≡`haina_logo_official_white.png`），另加 `LOGO_CONTACT_SHEET.png` 与本文档。

**排版建议**
- 封面（深蓝 `#06182A` / `#0B2947`）：`haier_logo_white.png` + `haina_logo_official_white.png`（或 `haina_logo_light.png`）横向并置，两者高度对齐（海纳云标识字高与 Haier 字标接近，视觉重量平衡）；间隔 ≥ 标识高度的 1.5 倍。
- 内页页脚/页眉（浅底）：`haier_logo_blue.png` / `haina_logo_official_orange.png`；单行高度建议 4–5 mm（Beamer 版面），即宽度约 13–17 mm。
- 组合标 `haier_group_lockup_*` 适合「关于海尔 / 生态背景」整页，或封面副标题位；含官方口号，不适合页脚小尺寸（口号会糊）。
- 禁止：拉伸变形、加描边/阴影、改色（除已标注的可选改色文件）、在花纹/照片背景上直接压透明反白标识（需垫纯色或半透明底板）。

---

## 2. 来源与获取方式

### 2.1 海尔集团（Haier）

| 资源 | 直链 URL | 参照页面 |
|---|---|---|
| 字标 660×200（蓝，透明） | `https://imagegroup1.haier.com/images/hg2020_header_logo.png` | `https://www.haier.com/group/`（海尔集团官网首页页眉） |
| 集团组合标 432×195（蓝，透明） | `https://imagegroup1.haier.com/images/hg2020_header_logo_2026.png` | 同上（2026 版页眉 logo） |
| 集团组合标 432×195（反白，透明） | `https://imagegroup1.haier.com/images/hg2020_header_logo_w_2026.png` | 同上 |
| 英文站同源组合标（备查） | `https://imagegroup1.haier.com/global/images/hg2020_header_logo_2026.png` | `https://www.haier.com/global/` |

- **获取日期**：2026-12-06
- **获取方式**：`curl`（带浏览器 UA 与 `Referer: https://www.haier.com/group/`）直接下载官方 CDN 资源；页面结构经 `web_fetch` 读取（`www.haier.com` 主站对脚本直连有 WAF：返回 302 循环 / 403，故不用脚本抓页面 HTML）。
- **未采用的备选**：
  - `https://image.haier.com/cn/images/newlogo_haier_left_b.png`（400×180，产品站页眉）：右侧口号文字被裁切（末字「能」缺笔），且宽度 < 600px，故不采用；
  - `https://image.haier.com/cn/images/newlogo_haier_left_w.png`（400×180，反白版）：同上。
- **画质核验**：660×200 为官方站点原生位图（非放大），`H` 字高 183px，透明通道干净；与 2026 组合标中的「Haier」字标做轮廓比对（阈值化 IoU≈0.92），字形一致。

### 2.2 海纳云（Haina Cloud）

| 资源 | 直链 URL | 参照页面 |
|---|---|---|
| 官方 Logo sprite（540×250，含橙/白两层） | `https://www.hainayun.net/_next/static/images/sprite.logo-ded9e6f4821ca3fd3609e73fe46041ee.png` | `https://www.hainayun.net/`（海纳云官网首页，页面标题「海纳云（官网）城市基础设施数智化解决方案服务商」） |

- **获取日期**：2026-12-06
- **获取方式**：Chrome headless 访问官网 → 解析网络日志定位页眉 `.logo` 的 CSS 背景图（同站 CSS `styles.*.chunk.css`：`.logo{background-image:url(/_next/static/images/sprite.logo-…png); background-size:100%}`；桌面端显示 180×40，资源约 2×）→ `curl` 下载 → 按 alpha 行分布拆分为上下两层：
  - 上层：官方**橙色**版（主色 `#FF6400`），用于浅底；
  - 下层：官方**白色**版，用于深底。
  - 裁切后各 367×88，均为官方原始像素，未重绘、未改字形。
- **交叉验证**：百度百科「海纳云物联科技有限公司」词条图（白色标识 + 橙底，1046×1046，`https://bkimg.cdn.bcebos.com/pic/267f9e2f070828381f305079ffccbe014c086e065b1a`）与官网 sprite 的白色标识在比例、笔画上一致；官网首屏渲染截图（Chrome headless，2026-12-06）亦显示白色标识用于蓝色头部。三方一致，判定为官方标识。

### 2.3 网络条件与限制（如实记录）

- **可达**：`haier.com`（经 `web_fetch`）、`image.haier.com`、`imagegroup1.haier.com`、`www.hainayun.net`、`baike.baidu.com` 及其 `bkimg.cdn.bcebos.com`、`cn.bing.com`、`image.baidu.com`。
- **不可达（连接超时/被重置）**：`upload.wikimedia.org`、`commons.wikimedia.org`、`zh.wikipedia.org`、`cdn.jsdelivr.net`、`cdn.simpleicons.org`、`unpkg` 上的第三方 logo 包、`www.hainacloud.com`（DNS 解析到 54.222.202.202，但连接超时）、`web.archive.org`、`r.jina.ai`。
- **因此未取得**：
  1. Wikimedia Commons 的 `File:Haier logo.svg`（SVG 矢量）——外网不可达；
  2. 海尔「媒体资料库 / Media Kit」中的品牌包（`https://www.haier.com/group/press-events/materials/`、`https://www.haier.com/global/press-events/materials/?category=Data Library`）——页面为 JS 动态加载，未取得可下载的 VI 手册 / logo 压缩包；
  3. `www.hainacloud.com`（海纳云另一官网域名）——不可达，改由官方现用站点 `www.hainayun.net` 取得标识。
- **矢量（SVG）结论**：本次**未交付 SVG**；已交付 ≥600px 的官方透明 PNG（`haier_logo_blue.png` 660×200，满足任务「至少一份 ≥600px 宽」要求）。若后续拿到官方 VI 包，建议以官方 SVG/EPS 直接替换同名 PNG 并在 beamer 中改用 `\includegraphics` 引用。

---

## 3. 官方色值

### 3.1 海尔蓝

| 值 | 来源 | 说明 |
|---|---|---|
| `#005AAB`（RGB 0,90,171） | **官方 Logo PNG 像素实测**：`hg2020_header_logo.png` 中纯色区域取样（无损 PNG，55,547 个像素完全一致） | 2026 组合标实测为 `#005AAA`（RGB 0,90,170），可视作同一色 |
| `#005EB8` | 本项目模板 `competition_ppt/theme/palette.sty` 的 `zbBlue`（模板作者定义） | 与官方 PNG 实测值仅差 R0/G4/B13，肉眼几乎不可辨；若要求「标识与主题严格同色」，建议把模板主色改为 `#005AAB` |
| `#00417D` / `#4C8FC7` | 同 `palette.sty`（深/浅压） | 模板辅助色，非官方 VI 值 |

> **官方 VI 标准色值未能取得可引用来源**：海尔官方「媒体资料库」需要 JS 交互下载，外网（Wikimedia/Google 等）不可达，本次未找到可公开引用的海尔 VI 手册页面。因此**不引用未经核实的 Pantone/HEX「官方标准色」说法**；上表以**官方 PNG 实测值**为可复核依据，并保留模板现有值供排版参考。

### 3.2 海纳云

| 值 | 来源 | 说明 |
|---|---|---|
| `#FF6400`（RGB 255,100,0） | **官方 sprite 实测**（纯色区域 10,853 像素完全一致） | 海纳云标识的官方品牌橙 |
| `#0F69FF` | **官网 CSS 实测**（`styles.48f0bea4.chunk.css` 等，出现 147 次，为站点主色） | 官网 UI 主蓝，可用于「海纳云」相关色块/强调，但**不是**标识本身颜色 |
| `#EB6830` | 百度百科词条图橙底（JPEG 采样） | 第三方配图底色，非官方标准值，仅作交叉验证参考 |

---

## 4. 授权与使用说明（重要）

1. **权利归属**：「Haier」「海尔」及集团标识、「海纳云」标识与图形（含旋转云纹标记）均为**海尔集团**及**海纳云（青岛海纳云科技控股有限公司）**的注册商标/企业标识，相关权利归其所有；本次仅从官方公网页面获取公开资源。
2. **使用范围**：仅用于「2026 校园创客 AI 挑战赛」参赛路演 PPT 中表明品牌归属、主办/产业方身份，属正当引用（nominal use）。**不得**用于产品包装、广告投放、对外商业宣传或再分发；**不得**暗示赛事方/企业对参赛方案的官方认证或背书。
3. **未取得书面授权**：本次未向企业申请品牌授权，亦未取得官方品牌包；若赛事组织方或海尔/海纳云提供正式品牌素材包，**应以其为准替换本目录文件**，并按官方规范（最小尺寸、留白、禁用改色/变形/加特效）执行。
4. **改动声明**：
   - 「官方原图」文件（`haier_logo_blue`、`haier_group_lockup_*`、`haina_logo_official_*`）为官方资源原样导出，仅做了「拆层/裁掉透明留白」处理，未改字形、比例、颜色；
   - 「派生」文件为本次制作：反白（颜色替换，alpha 不变）、2×/3× 插值放大、以及**明确标注的**非官方改色 `haina_logo_haierblue_optional.png`。对外正式使用前建议仅使用官方原图。
5. **来源可追溯**：所有 URL 与获取日期见 §2；`LOGO_CONTACT_SHEET.png` 记录了每个文件的实际渲染效果，便于逐项核对。

---

## 5. 自检记录（read_image 验收）

- 检查项：清晰度（无锯齿/糊成一团）、透明底（无白底/黑底残留）、无水印（无「摄图网/千图网/昵图网」等字样）、在浅底与深底均可辨识、字母/汉字完整无裁切。
- 方法：每个文件合成到浅底 `#FBFDFF` 与深底 `#06182A` 上逐一目视检查（**15 个图形文件全部出现在** `LOGO_CONTACT_SHEET.png` 中）；并用 Pillow 校验尺寸、RGBA 模式、alpha 透明像素占比、主色取值、md5 副本一致性。
- 结果：**15 个图形文件全部通过**（另有 `LOGO_CONTACT_SHEET.png` 与 `SOURCES.md` 两个非素材文件）。
  - 海尔字标 `r` 字母为官方设计中的斜切终端，紧贴画布右边缘属官方原图切图特点（放大 6× 检查确认非裁切）；
  - 官方反白组合标（`haier_group_lockup_white.png`）文字细小，在页脚类小尺寸下会糊，已在上表标注「≥30mm 且用于整页/副标题」；
  - 海纳云标识 367×88 为官方原始分辨率（原生约 2× 屏显），常规页脚/封面尺寸足够；大尺寸场景用 3× 插值版并知悉其非新增信息。

---

## 附录 A：任务命名对照

| 任务中的文件名 | 实际交付 | 说明 |
|---|---|---|
| `haier_logo.(png\|svg)` | `haier_logo.png`（默认）/ `haier_logo_blue.png` / `haier_logo_white.png`（+2×） | 官方 PNG 已满足「≥600px、透明、无水印」；SVG 未取得（见 §2.3） |
| `haina_logo.(png\|svg)` | `haina_logo.png`（默认）/ `haina_logo_official_orange.png` / `haina_logo_official_white.png`（+3×） | 官方标识已找到，**未使用占位方案** |
| `haina_logo_placeholder.png` | **未生成**（不需要） | 占位文案仅当官方标识不可得时使用；本次已取得官方版本 |
| `haina_logo_dark.png`（浅底） | `haina_logo_dark.png` ≡ 官方橙 | 命名兼容，便于模板直接引用 |
| `haina_logo_light.png`（深底） | `haina_logo_light.png` ≡ 官方白 | 命名兼容 |

## 附录 B：占位方案的备用说明（未交付，仅备案）

若后续官方标识被替换或不可用，可按以下方式生成占位（本次已实测可行，但**未**放入本目录以免与官方素材混淆）：
- 字体：PingFang SC（本机实际路径为 `/System/Library/AssetsV2/com_apple_MobileAsset_Font8/86ba2c91f017a3749571a82f2c6d890ac7ffb2fb.asset/AssetData/PingFang.ttc`，字体索引 3=Regular / 7=Medium / 11=Semibold；任务书中的 `/System/Library/Fonts/PingFang.ttc` 在本机不存在，备选 `Hiragino Sans GB.ttc`、`STHeiti Medium.ttc` 可用）；
- 方案：Pillow 直接排版（或 HTML + Chrome headless `--screenshot`）生成：海尔蓝 `#005AAB` 底 + 白色「海纳云」+ 旋转云纹抽象标记；同时导出深底反白版；
- 命名：`haina_logo_placeholder.png`，并在本文件标注「占位，待替换」。
