#!/usr/bin/env node
/**
 * 智标 AI 比赛 PPT 截图采集（适配 2026-12 新版前端）
 *
 * 设计约束（与 AGENTS.md 一致）：
 *  - 只调用 GET 接口与只读页面，不启动/重启服务、不写数据库；
 *  - 不修改后端状态、不触发核验/识别任务，不 P 图、不拼接不存在的状态；
 *  - 测试项目/probe 项目只在页面显示层用 display:none 隐藏，并在 manifest.notes 里记录；
 *  - 每张截图前做自检（关键文本、行数、抽屉、原文页图），失败自动重试一次；
 *  - manifest 里记录截图可见的计数与来源项目，方便 PPT 与汇报口径核对。
 *
 * 用法：
 *   node competition_ppt/tools/capture_screenshots.mjs            # 全量（覆盖 01–08 与 manifest.json）
 *   ZHB_ONLY=02,03 node competition_ppt/tools/capture_screenshots.mjs  # 只拍部分，不覆盖成品 manifest
 *
 * 环境变量：
 *   ZHB_BASE_URL       前端地址，默认 http://127.0.0.1:5173
 *   ZHB_API_BASE       后端 API 前缀，默认 http://127.0.0.1:8000/api/v1
 *   ZHB_PROJECT_ID     主演示项目，默认数字孪生大屏公开招标文件项目
 *   ZHB_CHECKS_FALLBACK_PROJECT  指定 06_checks 的备用项目；默认自动挑选“真实有核验结果”的项目
 *   ZHB_ONLY           逗号分隔的文件前缀，调试只拍子集
 *   ZHB_DEBUG_PORT     复用/启动 Chrome 的调试端口，默认 9222
 *   ZHB_CHROME         Chrome 可执行文件路径
 *   ZHB_CHROME_PROFILE Chrome 用户目录，默认 /tmp/zhb-screenshot-profile
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { spawn } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const SCREENSHOT_DIR = join(ROOT, "assets", "screenshots");
const EVIDENCE_DIR = join(SCREENSHOT_DIR, "_evidence");

const CONFIG = {
  baseUrl: (process.env.ZHB_BASE_URL || "http://127.0.0.1:5173").replace(/\/+$/, ""),
  apiBase: (process.env.ZHB_API_BASE || "http://127.0.0.1:8000/api/v1").replace(/\/+$/, ""),
  projectId: process.env.ZHB_PROJECT_ID || "PRJ-98462dfb-8c5f-4508-abc5-73022bc6c002",
  checksFallbackProject: process.env.ZHB_CHECKS_FALLBACK_PROJECT || "",
  only: (process.env.ZHB_ONLY || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean),
  debugPort: Number(process.env.ZHB_DEBUG_PORT || 9222),
  chromePath: process.env.ZHB_CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  chromeProfile: process.env.ZHB_CHROME_PROFILE || "/tmp/zhb-screenshot-profile",
  viewport: { width: 1680, height: 1050, deviceScaleFactor: 2 },
  settleMs: 900,
  /** 项目列表里属于测试/回归/空白上传的项目，只在显示层隐藏。 */
  hideProjectPatterns: ["probe", "回归", "^招标文件$"],
};

let spawnedChrome = null;

/* ------------------------------------------------------------------------- */
/* 日志                                                                       */
/* ------------------------------------------------------------------------- */
function log(message) {
  console.log(message);
}
function logStep(message) {
  console.log(`\n== ${message}`);
}
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/* ------------------------------------------------------------------------- */
/* 后端只读查询：用于描述中的真实数字与 06 备用项目选择                       */
/* ------------------------------------------------------------------------- */
async function apiGet(path) {
  const res = await fetch(`${CONFIG.apiBase}${path}`, { headers: { accept: "application/json" } });
  if (!res.ok) throw new Error(`GET ${CONFIG.apiBase}${path} -> HTTP ${res.status}`);
  return res.json();
}

/* ------------------------------------------------------------------------- */
/* CDP 客户端（Node 22 内置 WebSocket，不安装依赖）                            */
/* ------------------------------------------------------------------------- */
class CDP {
  static async connect(wsUrl) {
    const ws = new WebSocket(wsUrl);
    await new Promise((done, fail) => {
      ws.addEventListener("open", done, { once: true });
      ws.addEventListener("error", (e) => fail(new Error(`CDP WebSocket 连接失败: ${e.message || ""}`)), {
        once: true,
      });
    });
    return new CDP(ws);
  }

  constructor(ws) {
    this.ws = ws;
    this.nextId = 0;
    this.pending = new Map();
    this.listeners = new Map();
    ws.addEventListener("message", (ev) => this.#onMessage(ev));
    ws.addEventListener("close", () => {
      for (const { reject } of this.pending.values()) reject(new Error("CDP 连接已关闭"));
      this.pending.clear();
    });
  }

  #onMessage(ev) {
    const raw = typeof ev.data === "string" ? ev.data : Buffer.from(ev.data).toString("utf8");
    let msg;
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }
    if (msg.id && this.pending.has(msg.id)) {
      const { resolve, reject, timer } = this.pending.get(msg.id);
      clearTimeout(timer);
      this.pending.delete(msg.id);
      if (msg.error) reject(new Error(`${msg.error.message || "CDP 错误"} ${JSON.stringify(msg.error.data || "")}`));
      else resolve(msg.result);
      return;
    }
    if (msg.method && this.listeners.has(msg.method)) {
      for (const listener of this.listeners.get(msg.method)) listener(msg.params || {});
    }
  }

  #on(method, listener) {
    if (!this.listeners.has(method)) this.listeners.set(method, new Set());
    this.listeners.get(method).add(listener);
  }

  #off(method, listener) {
    this.listeners.get(method)?.delete(listener);
  }

  waitEvent(method, timeoutMs = 20000) {
    return new Promise((resolveEvent, rejectEvent) => {
      const timer = setTimeout(() => {
        this.#off(method, handler);
        rejectEvent(new Error(`等待 CDP 事件超时: ${method}`));
      }, timeoutMs);
      const handler = (params) => {
        clearTimeout(timer);
        this.#off(method, handler);
        resolveEvent(params);
      };
      this.#on(method, handler);
    });
  }

  send(method, params = {}, timeoutMs = 30000) {
    return new Promise((resolveSend, rejectSend) => {
      const id = ++this.nextId;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        rejectSend(new Error(`CDP 调用超时: ${method}`));
      }, timeoutMs);
      this.pending.set(id, { resolve: resolveSend, reject: rejectSend, timer });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
      userGesture: true,
    });
    if (result.exceptionDetails) {
      const detail = result.exceptionDetails.exception?.description || result.exceptionDetails.text || "";
      throw new Error(`页面脚本异常: ${String(detail).slice(0, 500)}`);
    }
    return result.result?.value;
  }
}

/* ------------------------------------------------------------------------- */
/* PNG 尺寸 / 哈希（只读文件头，不引入图像库）                                 */
/* ------------------------------------------------------------------------- */
function readPngSize(buffer) {
  const signature = buffer.subarray(0, 8).toString("hex");
  if (signature !== "89504e470d0a1a0a" || buffer.length < 24) throw new Error("截图不是合法 PNG");
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20) };
}
function sha256(buffer) {
  return createHash("sha256").update(buffer).digest("hex");
}

/* ------------------------------------------------------------------------- */
/* 浏览器启动 / 复用                                                           */
/* ------------------------------------------------------------------------- */
async function devtoolsJson(path, init) {
  const res = await fetch(`http://127.0.0.1:${CONFIG.debugPort}${path}`, init);
  if (!res.ok) throw new Error(`${path} -> HTTP ${res.status}`);
  return res.json();
}

async function ensureChrome() {
  try {
    const version = await devtoolsJson("/json/version");
    if (version?.webSocketDebuggerUrl) {
      log(`  · 复用已运行的 Chrome 调试端口 ${CONFIG.debugPort}（${version.Browser}）`);
      return { spawned: false, child: null, version };
    }
  } catch {
    /* 端口上没有 Chrome，继续启动 */
  }
  if (!CONFIG.chromePath) throw new Error("未配置 Chrome 可执行文件路径（ZHB_CHROME）");
  const args = [
    "--headless=new",
    // DSH 沙箱下 Chrome 自带沙箱会因文件权限崩溃，必须关闭；仅用于本机只读截图。
    "--no-sandbox",
    "--disable-gpu",
    "--disable-software-rasterizer",
    "--disable-dev-shm-usage",
    "--hide-scrollbars",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-crash-reporter",
    "--remote-allow-origins=*",
    `--user-data-dir=${CONFIG.chromeProfile}`,
    `--remote-debugging-port=${CONFIG.debugPort}`,
    `--window-size=${CONFIG.viewport.width},${CONFIG.viewport.height}`,
    "about:blank",
  ];
  log(`  · 启动 headless Chrome: ${CONFIG.chromePath}`);
  const child = spawn(CONFIG.chromePath, args, { stdio: "ignore" });
  spawnedChrome = child;
  const deadline = Date.now() + 30000;
  let lastError;
  while (Date.now() < deadline) {
    await delay(250);
    try {
      const version = await devtoolsJson("/json/version");
      if (version?.webSocketDebuggerUrl) return { spawned: true, child, version };
    } catch (e) {
      lastError = e;
    }
  }
  child.kill("SIGKILL");
  throw new Error(`headless Chrome 未能在 30s 内提供调试端口: ${lastError?.message || ""}`);
}

async function createPageTarget() {
  const target = await devtoolsJson(`/json/new?url=${encodeURIComponent("about:blank")}`, { method: "PUT" });
  if (!target?.webSocketDebuggerUrl) throw new Error("无法创建 Chrome 页面 target");
  return target;
}
async function closePageTarget(targetId) {
  try {
    await fetch(`http://127.0.0.1:${CONFIG.debugPort}/json/close/${targetId}`);
  } catch {
    /* 关闭失败不影响截图结果 */
  }
}

/* ------------------------------------------------------------------------- */
/* 页面等待 / 导航                                                             */
/* ------------------------------------------------------------------------- */
const ERROR_TEXTS = ["工作区加载失败", "查看原文加载失败", "应用加载失败", "Something went wrong"];

async function navigate(conn, url) {
  const loaded = conn.waitEvent("Page.loadEventFired", 30000).catch(() => null);
  await conn.send("Page.navigate", { url });
  await loaded;
  await conn.evaluate(
    "document.readyState === 'complete' || new Promise((r) => document.addEventListener('load', () => r(true), { once: true }))",
  );
}

/** 等待页面把真实后端数据渲染出来：无报错、无 Spin、关键文本齐全、卡片/行数达标。 */
async function waitPageReady(conn, shot) {
  const markers = shot.requireText || [];
  const rowsNeeded = shot.requireRows || 0;
  const selector = shot.rowSelector || ".ant-table-tbody tr.ant-table-row";
  const expression = `(() => {
    const text = document.body ? document.body.innerText : "";
    if (!document.querySelector("#root")) return { s: "no-root" };
    if (document.querySelector("vite-error-overlay")) return { s: "vite-error" };
    const err = ${JSON.stringify(ERROR_TEXTS)}.find((m) => text.includes(m));
    if (err) return { s: "error", detail: text.slice(0, 400) };
    const spin = document.querySelector(".ant-spin-spinning");
    if (spin) return { s: "spin", detail: (spin.innerText || "").replace(/\\s+/g, " ").slice(0, 60) };
    const missing = ${JSON.stringify(markers)}.filter((m) => !text.includes(m));
    if (missing.length) return { s: "missing", detail: missing.join(" | ") };
    const rows = document.querySelectorAll(${JSON.stringify(selector)}).length;
    if (rows < ${rowsNeeded}) return { s: "rows", detail: String(rows) };
    return { s: "ok", rows, chars: text.length };
  })()`;
  const deadline = Date.now() + (shot.timeoutMs || 45000);
  let last = "init";
  while (Date.now() < deadline) {
    const state = await conn.evaluate(expression);
    if (state.s === "ok") return state;
    if (state.s === "error") throw new Error(`页面报错: ${state.detail}`);
    if (state.s === "vite-error") throw new Error("Vite 错误覆盖层出现（前端编译/运行错误）");
    last = `${state.s}${state.detail ? ":" + state.detail : ""}`;
    await delay(250);
  }
  throw new Error(`等待真实数据渲染超时（最后状态: ${last}）`);
}

async function scrollWindow(conn, y) {
  const actual = await conn.evaluate(
    `(() => { window.scrollTo(0, ${Math.round(y)}); return Math.round(window.scrollY); })()`,
  );
  await delay(500);
  return actual;
}

async function screenshot(conn) {
  const { data } = await conn.send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
    captureBeyondViewport: false,
  });
  const buffer = Buffer.from(data, "base64");
  return { buffer, ...readPngSize(buffer) };
}

/** 从页面可见文本里抽取关键计数，写进 manifest，避免描述与截图不一致。 */
async function extractTextMetrics(conn, patterns) {
  return conn.evaluate(`(() => {
    const text = document.body ? document.body.innerText : "";
    const out = {};
    const patterns = ${JSON.stringify(patterns)};
    for (const [key, source] of Object.entries(patterns)) {
      const match = text.match(new RegExp(source));
      if (match) out[key] = match.slice(1).filter((v) => v !== undefined).join("|");
    }
    return out;
  })()`);
}

/* ------------------------------------------------------------------------- */
/* 页面操作（只做显示层）                                                     */
/* ------------------------------------------------------------------------- */

/**
 * 在项目首页隐藏测试/回归/空白上传项目卡片：
 *  - 名称命中 hideProjectPatterns 的直接隐藏；
 *  - 同名项目只保留最先出现的一张卡片；
 *  - 全部通过 DOM display:none 实现，不调用任何写接口。
 */
function makeHideProjectCards() {
  return `(() => {
    const patterns = ${JSON.stringify(CONFIG.hideProjectPatterns)}.map((p) => new RegExp(p, "i"));
    const seen = new Set();
    const hidden = [];
    const kept = [];
    for (const card of document.querySelectorAll("a.project-card")) {
      const text = (card.innerText || "").replace(/\\s+/g, " ").trim();
      const name = (card.querySelector("h3, .project-name, strong")?.innerText || text).replace(/\\s+/g, " ").trim();
      const test = patterns.some((re) => re.test(name)) || patterns.some((re) => re.test(text));
      const duplicate = seen.has(name);
      if (test || duplicate) {
        card.style.display = "none";
        hidden.push((duplicate ? "重复:" : "") + name.slice(0, 48));
        continue;
      }
      seen.add(name);
      kept.push(name.slice(0, 48));
    }
    return { hidden, kept };
  })()`;
}

/** 打开「查看原文」抽屉：点击招标要求表格里第一个「第 N 页」按钮，等待真实页图加载。 */
async function openSourceDrawer(conn) {
  const clicked = await conn.evaluate(`(() => {
    const btn = Array.from(document.querySelectorAll("button.source-link")).find((b) => /第\\s*\\d+\\s*页/.test(b.innerText || ""));
    if (!btn) return null;
    const row = btn.closest("tr");
    const payload = {
      button: (btn.innerText || "").trim(),
      rowText: row ? (row.innerText || "").replace(/\\s+/g, " ").slice(0, 80) : "",
    };
    btn.click();
    return payload;
  })()`);
  if (!clicked) throw new Error("招标要求表格里找不到「第 N 页」原文入口");
  const deadline = Date.now() + 30000;
  let state = null;
  while (Date.now() < deadline) {
    state = await conn.evaluate(`(() => {
      const drawer = document.querySelector(".ant-drawer-content");
      if (!drawer) return { s: "no-drawer" };
      const text = drawer.innerText || "";
      if (text.includes("查看原文加载失败")) return { s: "error", detail: text.slice(0, 300) };
      if (!text.includes("查看原文")) return { s: "no-title" };
      if (!text.includes("引用内容")) return { s: "no-quote" };
      const img = document.querySelector(".source-image");
      if (!img) return { s: "no-image" };
      if (!img.complete || !img.naturalWidth) return { s: "image-loading" };
      return {
        s: "ok",
        pageLabel: (text.match(/第\\s*\\d+\\s*页\\s*\\/\\s*共\\s*\\d+\\s*页/) || [null])[0],
        footerLabel: (text.match(/原件页脚(?:标注)?\\s*\\d+/) || [null])[0],
        fileName: text.split("\\n").map((v) => v.trim()).find((v) => /\\.(docx|pdf)$/i.test(v)) || "",
        image: { naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight },
      };
    })()`);
    if (state.s === "ok") return { ...clicked, ...state };
    if (state.s === "error") throw new Error(`查看原文抽屉报错: ${state.detail}`);
    await delay(300);
  }
  throw new Error(`查看原文抽屉未就绪: ${JSON.stringify(state)}`);
}

/* ------------------------------------------------------------------------- */
/* 数据快照：只读，用于描述与 06 兜底选择                                       */
/* ------------------------------------------------------------------------- */
async function loadDataset() {
  const pid = encodeURIComponent(CONFIG.projectId);
  const [project, projects, files, requirements, materials, board, checks] = await Promise.all([
    apiGet(`/projects/${pid}`),
    apiGet("/projects"),
    apiGet(`/projects/${pid}/files`),
    apiGet(`/projects/${pid}/requirements`),
    apiGet(`/projects/${pid}/materials?include_history=true`),
    apiGet(`/projects/${pid}/requirement-board`).catch(() => null),
    apiGet(`/projects/${pid}/checks`),
  ]);
  const currentMaterials = (materials.items || []).filter((m) => m.artifact_state === "current").length;
  const boardSummary = board?.summary || {};
  return {
    project,
    projects,
    files,
    requirements,
    materials,
    board,
    boardSummary,
    checks,
    currentMaterials,
    coverage: requirements.extraction?.coverage || {},
  };
}

/**
 * 06_checks 的来源项目选择：
 *  - 主项目已有核验结果：直接用主项目；
 *  - 主项目没有（要求未确认、未跑核验）：挑一个“真实跑过核验”的项目，优先非测试项目；
 *  - 都不满足：如实截主项目空态，不伪造。
 */
async function resolveChecksPlan(dataset) {
  const mainItems = dataset.checks.items || [];
  if (mainItems.length > 0) {
    return { projectId: CONFIG.projectId, name: dataset.project.name, checks: dataset.checks, source: "main" };
  }
  log("  ! 主项目核验结果为空（未确认要求/未跑核验，脚本不改库），准备选择真实核验项目做 06_checks.png 兜底");
  const candidates = [];
  for (const project of dataset.projects.items || []) {
    const id = project.project_id;
    if (id === CONFIG.projectId) continue;
    try {
      const checks = await apiGet(`/projects/${encodeURIComponent(id)}/checks`);
      const count = (checks.items || []).length;
      if (count > 0) candidates.push({ projectId: id, name: project.name, checks, count });
    } catch {
      /* 个别项目读不到核验结果不影响兜底选择 */
    }
  }
  if (CONFIG.checksFallbackProject) {
    const pinned = candidates.find((c) => c.projectId === CONFIG.checksFallbackProject);
    if (pinned) return { ...pinned, source: "fallback" };
  }
  const testRe = /probe|回归|^招标文件$/i;
  const preferred = candidates.filter((c) => !testRe.test(c.name)).sort((a, b) => b.count - a.count);
  const chosen = preferred[0] || candidates.sort((a, b) => b.count - a.count)[0];
  if (!chosen) {
    return { projectId: CONFIG.projectId, name: dataset.project.name, checks: dataset.checks, source: "main-empty" };
  }
  log(`  ! 改用项目「${chosen.name}」（${chosen.count} 条真实核验结果）作为 06_checks.png 来源`);
  return { ...chosen, source: "fallback" };
}

/* ------------------------------------------------------------------------- */
/* 截图清单定义（新版前端：概览 / 招标要求 / 材料库 / 核验结果 / 业绩证据 /   */
/*               材料对照 / 处理记录）                                        */
/* ------------------------------------------------------------------------- */
function buildShots({ dataset, checksPlan, pid, checksPid }) {
  const totalRequirements = dataset.requirements.items.length;
  const materialItems = dataset.boardSummary.material_items ?? "?";
  const attentionItems = dataset.boardSummary.attention_items ?? "?";
  const checksItems = checksPlan.checks.items || [];
  const checkStates = [...new Set(checksItems.map((i) => i.result?.check_state || i.action_state).filter(Boolean))];

  return [
    {
      file: "01_projects.png",
      path: "/projects",
      title: "项目首页：项目列表与招标文件上传入口",
      requireText: ["我的项目", "上传招标文件", dataset.project.name],
      rowSelector: "a.project-card",
      requireRows: 1,
      scrollY: 0,
      timeoutMs: 45000,
      prep: makeHideProjectCards(),
      verify: async (conn) =>
        conn.evaluate(`(() => {
          const visible = Array.from(document.querySelectorAll("a.project-card")).filter((c) => c.offsetParent !== null);
          const names = visible.map((c) => (c.innerText || "").replace(/\\s+/g, " ").slice(0, 60));
          return { visibleCount: visible.length, visibleNames: names };
        })()`),
      description:
        `项目首页：真实项目列表（数据库内共 ${dataset.projects.items.length} 个项目，含测试与重复项目）。` +
        `截图前用 DOM display:none 隐藏 probe/回归/空白上传项目和重名项目卡片（仅显示层，未改数据库）`,
    },
    {
      file: "02_requirements.png",
      path: `/projects/${pid}/requirements`,
      title: "招标要求：审查项、需准备材料与原文页码",
      requireText: ["材料先核验，其余要求单独交底", "材料核验要求", "本项目要求", "第 11 页"],
      requireRows: 3,
      scrollY: 420,
      timeoutMs: 45000,
      metrics: {
        materialItems: "材料核验要求\\s*(\\d+)",
        attentionItems: "投标注意事项\\s*(\\d+)",
        requirementCount: "共\\s*(\\d+)\\s*项",
      },
      description:
        `招标要求（材料核验要求）：${materialItems} 个审查项、投标注意事项 ${attentionItems} 个，共 ${totalRequirements} 条已提取要求；` +
        `每项给出关联原文要求、需准备材料、复核状态与「第 N 页」原文入口；` +
        `当前材料核验要求已确认 ${dataset.boardSummary.material_all_confirmed ?? "?"} / 待确认 ${dataset.boardSummary.material_pending ?? "?"}，` +
        `页面如实提示「招标要求基于较早版本、需重新确认」`,
    },
    {
      file: "03_materials.png",
      path: `/projects/${pid}/materials`,
      title: "材料库：原件被读成可核验的结构化信息",
      requireText: ["把原件整理成可核验的材料", "需要人工复核", "整理材料"],
      rowSelector: ".material-card-head",
      requireRows: 6,
      scrollY: 420,
      timeoutMs: 45000,
      metrics: {
        currentMaterials: "(\\d+)\\s*当前材料",
        identified: "(\\d+)\\s*识别完整",
        pendingReview: "(\\d+)\\s*待核对",
        materialTypes: "(\\d+)\\s*材料类型",
      },
      description:
        `材料库：${dataset.currentMaterials} 项当前材料、${dataset.files.items.length} 份原件与识别记录；` +
        `每张材料卡片展示从原件读到的字段、材料类型与「需要人工复核」提示，页面上方如实显示「识别完整 / 待核对」计数；` +
        `标签与归类只用于整理，不代表材料已经可用`,
    },
    {
      file: "04_evidence_manifest.png",
      path: `/projects/${pid}/evidence`,
      title: "业绩证据：按业绩项目归集合同、发票与验收",
      requireText: ["近三年同类业绩，材料是否成套", "按业绩项目查看", "南昌理工学院智能教学与实验室项目业绩材料"],
      rowSelector: ".instance-card",
      requireRows: 3,
      scrollY: 300,
      timeoutMs: 45000,
      metrics: {
        instances: "(\\d+)\\s*业绩项目",
        citedMaterials: "(\\d+)\\s*引用材料",
        estimatedScore: "(\\d+)\\s*原文预估（满分\\s*(\\d+)）",
        missingContract: "(\\d+)\\s*缺合同项目",
      },
      description:
        `业绩证据：按近三年同类业绩归集合同、发票、验收与公告，每个业绩项目一段证据链；` +
        `逐项标注「需要人工复核」，并说明原文预估分只按原文口径计算、最终以评标结果为准`,
    },
    {
      file: "05_material_classification.png",
      path: `/projects/${pid}/classification`,
      title: "材料对照：每个审查项手头有哪些材料",
      requireText: ["每个审查项，手头有哪些材料", "按审查项对照", "有相关材料"],
      rowSelector: ".mapping-card",
      requireRows: 3,
      scrollY: 380,
      timeoutMs: 45000,
      metrics: {
        items: "(\\d+)\\s*审查项",
        linked: "(\\d+)\\s*有相关材料",
        missing: "(\\d+)\\s*暂无直接材料",
        notApplicable: "(\\d+)\\s*不适用",
        currentAndGroups: "(\\d+)\\s*份当前材料，可归为\\s*(\\d+)\\s*组",
      },
      description:
        `材料对照：按审查项查看手头材料，区分「有相关材料 / 暂无直接材料 / 不适用」；` +
        `页面明确“有相关材料”不代表满足要求，“暂无直接材料”不能直接当成材料缺失`,
    },
    {
      file: "06_checks.png",
      path: `/projects/${checksPid}/checks`,
      title: "核验结果：逐项对照要求与材料",
      requireText: ["逐项对照要求与材料", "需要人工复核"],
      requireRows: 0,
      scrollY: 260,
      timeoutMs: 45000,
      metrics: {
        total: "共\\s*(\\d+)\\s*条要求",
        supported: "材料支持\\s*(\\d+)",
        missing: "缺少材料\\s*(\\d+)",
        needsReview: "需要人工复核\\s*(\\d+)",
        unchecked: "尚未核验\\s*(\\d+)",
      },
      description: checksItems.length
        ? `核验结果：项目「${checksPlan.name}」的真实核验矩阵 ${checksItems.length} 条（任务 ${checksPlan.checks.verification_job_id || "无"}，` +
          `输入版本 ${checksPlan.checks.input_revision ?? "无"}），状态包含 ${checkStates.join("、") || "待处理"}；` +
          `主项目当前 0 条核验结果（要求尚未确认），脚本不调用核验任务、不改数据库，因此改用该项目并保留主项目空态证据`
        : `核验结果：主项目当前没有核验结果（0 条），页面如实显示空态；未运行核验任务、未修改数据库`,
      preNavigation:
        checksPlan.source === "fallback"
          ? async (conn) => {
              // 先把主项目的真实空态留作证据（不调用核验、不写库），再导航到有核验结果的项目。
              await navigate(conn, `${CONFIG.baseUrl}/projects/${pid}/checks`);
              await waitPageReady(conn, {
                requireText: ["还没有可核验的要求"],
                requireRows: 0,
                timeoutMs: 30000,
              });
              await scrollWindow(conn, 0);
              await delay(CONFIG.settleMs);
              const emptyShot = await screenshot(conn);
              writeFileSync(join(EVIDENCE_DIR, "06_checks_main_empty.png"), emptyShot.buffer);
              log(`  · 已保留主项目核验空态证据: ${join(EVIDENCE_DIR, "06_checks_main_empty.png")}`);
            }
          : null,
    },
    {
      file: "07_tasks.png",
      path: `/projects/${pid}/records`,
      title: "处理记录：系统做过什么、结果如何",
      requireText: ["系统做过什么，结果如何", "处理内容", "已完成"],
      requireRows: 5,
      scrollY: 0,
      timeoutMs: 45000,
      metrics: {
        done: "(\\d+)\\s*完成次数",
        failed: "(\\d+)\\s*失败次数",
        total: "(\\d+)\\s*记录条数",
      },
      description:
        `处理记录：后端持久任务记录，区分完成 / 失败 / 进行中；失败的任务不会自动重试，` +
        `失败识别不把材料判成缺失，同一文件重试会保留多条记录`,
    },
    {
      file: "08_source_drawer.png",
      path: `/projects/${pid}/requirements`,
      title: "原文定位：点开页码，看到原件页图与原文",
      requireText: ["材料核验要求", "第 11 页"],
      requireRows: 1,
      scrollY: 0,
      timeoutMs: 45000,
      requireDrawer: true,
      requireSourceImage: true,
      action: openSourceDrawer,
      description:
        `原文定位：在招标要求里点击「第 11 页」打开「查看原文」抽屉，显示招标文件原件页图、` +
        `原件页脚标注、引用内容、页码与解析任务；页图由后端 /files/.../pages/11 实时提供`,
    },
  ];
}

/* ------------------------------------------------------------------------- */
/* 单张截图：导航 → 等待真实数据 → 显示层处理 → 滚动 → 自检 → 截图           */
/* ------------------------------------------------------------------------- */
async function verifyShot(conn, shot) {
  const info = await conn.evaluate(`(() => {
    const text = document.body ? document.body.innerText : "";
    const drawer = document.querySelector(".ant-drawer-content");
    const img = document.querySelector(".source-image");
    return {
      chars: text.length,
      rows: document.querySelectorAll(${JSON.stringify(shot.rowSelector || ".ant-table-tbody tr.ant-table-row")}).length,
      drawerPresent: !!drawer,
      drawerTitle: drawer ? (drawer.querySelector(".ant-drawer-title")?.innerText || "") : "",
      sourceImage: img ? { complete: img.complete, naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight } : null,
      probeVisible: /probe/i.test(text),
      errorText: ${JSON.stringify(ERROR_TEXTS)}.find((m) => text.includes(m)) || null,
    };
  })()`);
  if (info.errorText) throw new Error(`截图自检失败：页面出现错误文本「${info.errorText}」`);
  if (info.chars < 200) throw new Error(`截图自检失败：页面可见文本过少（${info.chars} 字符），疑似空白页`);
  if (shot.requireRows && info.rows < shot.requireRows) {
    throw new Error(`截图自检失败：卡片/行数 ${info.rows} < 期望 ${shot.requireRows}`);
  }
  if (shot.forbidProbeVisible && info.probeVisible) throw new Error("截图自检失败：仍能看到 probe 项目");
  if (shot.requireDrawer && !info.drawerPresent) throw new Error("截图自检失败：查看原文抽屉未打开");
  if (shot.requireSourceImage) {
    const img = info.sourceImage;
    if (!img || !img.complete || !img.naturalWidth) throw new Error("截图自检失败：原文页图未加载，不能把它伪装成已展示");
  }
  return info;
}

async function captureShot(conn, shot, { index, total, dataset, checksPlan }) {
  const url = `${CONFIG.baseUrl}${shot.path}`;
  const attempts = 2;
  let lastError = null;
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      log(`\n[${index}/${total}] ${shot.file}${attempt > 1 ? "（重试）" : ""}`);
      if (attempt === 1 && shot.preNavigation) await shot.preNavigation(conn);
      log(`  · 打开 ${url}`);
      await navigate(conn, url);
      const ready = await waitPageReady(conn, shot);
      log(`  · 真实数据已渲染（行/卡片 ${ready.rows}，可见文本 ${ready.chars} 字符）`);

      let prepInfo = null;
      if (shot.prep) {
        prepInfo = await conn.evaluate(shot.prep);
        if (prepInfo?.hidden?.length) log(`  · 显示层隐藏 ${prepInfo.hidden.length} 张项目卡片: ${prepInfo.hidden.join(" / ")}`);
        await delay(400);
      }
      if (shot.scrollY) {
        const actual = await scrollWindow(conn, shot.scrollY);
        log(`  · 页面滚动到 y=${actual}`);
      }
      let actionInfo = null;
      if (shot.action) {
        actionInfo = await shot.action(conn);
        log(`  · 页面操作完成: ${JSON.stringify(actionInfo).slice(0, 300)}`);
      }
      await conn.evaluate("document.fonts.ready.then(() => true)");
      await delay(CONFIG.settleMs);

      const info = await verifyShot(conn, shot);
      let extra = null;
      if (shot.verify) extra = await shot.verify(conn);
      const metrics = shot.metrics ? await extractTextMetrics(conn, shot.metrics) : null;
      log(
        `  · 自检通过（文本 ${info.chars} 字符，行/卡片 ${info.rows}` +
          `${info.drawerPresent ? "，抽屉已打开" : ""}` +
          `${info.sourceImage ? `，页图 ${info.sourceImage.naturalWidth}x${info.sourceImage.naturalHeight}` : ""}` +
          `${extra ? `，${JSON.stringify(extra)}` : ""}）`,
      );

      const image = await screenshot(conn);
      if (
        image.width !== CONFIG.viewport.width * CONFIG.viewport.deviceScaleFactor ||
        image.height !== CONFIG.viewport.height * CONFIG.viewport.deviceScaleFactor
      ) {
        throw new Error(`截图尺寸异常: ${image.width}x${image.height}`);
      }
      if (image.buffer.length < 20000) throw new Error(`截图文件过小（${image.buffer.length} bytes），疑似空白`);
      writeFileSync(join(SCREENSHOT_DIR, shot.file), image.buffer);
      log(`  ✓ 已保存 ${shot.file}（${image.width}x${image.height}, ${(image.buffer.length / 1024).toFixed(0)} KB）`);

      const notes = [];
      if (prepInfo?.hidden?.length) {
        notes.push(`显示层隐藏 ${prepInfo.hidden.length} 张测试/重复项目卡片（display:none，未改数据库）: ${prepInfo.hidden.join("、")}`);
      }
      if (actionInfo) {
        notes.push(
          `来源入口: ${actionInfo.button}；抽屉「${actionInfo.drawerTitle || "查看原文"}」；` +
            `${actionInfo.pageLabel || ""}；${actionInfo.footerLabel || ""}；页面图 ${actionInfo.image?.naturalWidth}x${actionInfo.image?.naturalHeight}`,
        );
      }
      if (shot.file === "06_checks.png" && checksPlan.source !== "main") notes.push(`06 来源项目: ${checksPlan.name}（${checksPlan.projectId}）`);
      if (extra) notes.push(`截图内可见项目: ${extra.visibleNames?.join("、") || ""}`);

      return {
        ok: true,
        manifestItem: {
          file: shot.file,
          url,
          title: shot.title,
          description: shot.description,
          captured_at: new Date().toISOString(),
          width: image.width,
          height: image.height,
          sha256: sha256(image.buffer),
          ...(metrics && Object.keys(metrics).length ? { metrics } : {}),
          ...(notes.length ? { notes: notes.join("；") } : {}),
        },
      };
    } catch (error) {
      lastError = error;
      log(`  ✗ 第 ${attempt} 次失败: ${error.message}`);
      if (attempt < attempts) await delay(2000);
    }
  }
  // 失败时保留诊断截图（不进入 manifest，避免把坏图当成品）。
  try {
    const image = await screenshot(conn);
    const evidenceName = `${shot.file.replace(/\.png$/, "")}_failed.png`;
    writeFileSync(join(EVIDENCE_DIR, evidenceName), image.buffer);
    log(`  · 失败诊断截图: ${join(EVIDENCE_DIR, evidenceName)}`);
  } catch {
    /* 诊断截图失败可忽略 */
  }
  return { ok: false, error: lastError?.message || "未知错误" };
}

/* ------------------------------------------------------------------------- */
/* 主流程                                                                     */
/* ------------------------------------------------------------------------- */
async function main() {
  log("智标 AI 比赛 PPT 截图采集（新版前端）");
  log(`  前端: ${CONFIG.baseUrl}`);
  log(`  后端: ${CONFIG.apiBase}`);
  log(`  项目: ${CONFIG.projectId}`);
  log(`  视口: ${CONFIG.viewport.width}x${CONFIG.viewport.height} @${CONFIG.viewport.deviceScaleFactor}x`);
  mkdirSync(SCREENSHOT_DIR, { recursive: true });
  mkdirSync(EVIDENCE_DIR, { recursive: true });

  logStep("0. 预检：读取真实后端数据（只读）");
  let dataset;
  try {
    dataset = await loadDataset();
  } catch (e) {
    throw new Error(
      `后端数据读取失败：${e.message}\n  请确认后端 http://127.0.0.1:8000 与前端 ${CONFIG.baseUrl} 正在运行（本脚本不会启动/重启它们）。`,
    );
  }
  log(
    `  · 项目「${dataset.project.name}」: 要求 ${dataset.requirements.items.length} 条 / 材料 ${dataset.currentMaterials} 项当前 / ` +
      `原件 ${dataset.files.items.length} / 材料核验要求 ${dataset.boardSummary.material_items ?? "?"} 项 / 核验结果 ${(dataset.checks.items || []).length} 条`,
  );
  try {
    const res = await fetch(CONFIG.baseUrl, { method: "GET" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  } catch (e) {
    throw new Error(`前端 ${CONFIG.baseUrl} 不可访问：${e.message}`);
  }

  logStep("1. 启动/复用 headless Chrome 并建立 CDP 连接");
  const chrome = await ensureChrome();
  const target = await createPageTarget();
  const conn = await CDP.connect(target.webSocketDebuggerUrl);
  log(`  · 页面 target: ${target.id}`);
  const report = { items: [], failures: [] };
  try {
    await conn.send("Page.enable");
    await conn.send("Runtime.enable");
    await conn.send("Network.enable");
    await conn.send("Emulation.setDeviceMetricsOverride", {
      width: CONFIG.viewport.width,
      height: CONFIG.viewport.height,
      deviceScaleFactor: CONFIG.viewport.deviceScaleFactor,
      mobile: false,
    });

    const checksPlan = await resolveChecksPlan(dataset);
    const pid = encodeURIComponent(CONFIG.projectId);
    const checksPid = encodeURIComponent(checksPlan.projectId);
    const shots = buildShots({ dataset, checksPlan, pid, checksPid });
    const selected = CONFIG.only.length ? shots.filter((shot) => CONFIG.only.some((p) => shot.file.startsWith(p))) : shots;

    logStep(`2. 逐页截图（共 ${selected.length} 张）`);
    let index = 0;
    for (const shot of selected) {
      index += 1;
      const result = await captureShot(conn, shot, { index, total: selected.length, dataset, checksPlan });
      if (result.ok) report.items.push(result.manifestItem);
      else report.failures.push({ file: shot.file, reason: result.error });
    }

    logStep("3. 写入 manifest.json");
    if (CONFIG.only.length) {
      log("  · ZHB_ONLY 调试模式：跳过 manifest 写入（成品 manifest 保持全量）");
    } else {
      report.items.sort((a, b) => a.file.localeCompare(b.file));
      writeFileSync(join(SCREENSHOT_DIR, "manifest.json"), JSON.stringify(report.items, null, 2) + "\n", "utf8");
      report.manifestPath = join(SCREENSHOT_DIR, "manifest.json");
    }

    if (checksPlan.source === "fallback") {
      writeFileSync(
        join(EVIDENCE_DIR, "06_checks_说明.md"),
        [
          "# 06_checks.png 数据来源说明",
          "",
          `- 主项目（${CONFIG.projectId}）当前核验结果为空：${(dataset.checks.items || []).length} 条。`,
          `  主项目要求 ${dataset.requirements.items.length} 条、已确认 ${dataset.boardSummary.material_all_confirmed ?? "?"} 条，`,
          "  未确认要求时前端不允许重新核验；生成核验结果需要调用核验任务（会写数据库、调用模型），",
          "  本截图任务明确不修改数据库，因此没有运行核验。",
          "",
          `- 06_checks.png 改用真实跑过核验的项目「${checksPlan.name}」（${checksPlan.projectId}），`,
          `  核验任务 ${checksPlan.checks.verification_job_id || "无"}，输入版本 ${checksPlan.checks.input_revision ?? "无"}。`,
          "- 主项目空态截图保留在 _evidence/06_checks_main_empty.png，未被伪造或替换内容。",
          "",
        ].join("\n"),
        "utf8",
      );
    } else {
      writeFileSync(
        join(EVIDENCE_DIR, "06_checks_说明.md"),
        [
          "# 06_checks.png 数据来源说明",
          "",
          `- 06_checks.png 直接使用主项目（${CONFIG.projectId}）的真实核验结果。`,
          `- 核验任务 ${checksPlan.checks.verification_job_id || "无"}，输入版本 ${checksPlan.checks.input_revision ?? "无"}。`,
          "",
        ].join("\n"),
        "utf8",
      );
    }
  } finally {
    await closePageTarget(target.id);
    if (chrome.spawned && chrome.child) {
      chrome.child.kill("SIGTERM");
      await delay(500);
    }
  }

  logStep("4. 结果汇总");
  for (const item of report.items) log(`  ✓ ${item.file}  ${item.width}x${item.height}  ${item.description}`);
  for (const failure of report.failures) log(`  ✗ ${failure.file}  ${failure.reason}`);
  log(`\nmanifest: ${report.manifestPath || "(调试模式未写入)"}`);
  log(`成功 ${report.items.length} 张，失败 ${report.failures.length} 张。`);
  if (report.failures.length) process.exitCode = 1;
}

main().catch((error) => {
  if (spawnedChrome && !spawnedChrome.killed) {
    spawnedChrome.kill("SIGTERM");
    spawnedChrome = null;
  }
  console.error(`\n截图采集失败: ${error.message}`);
  console.error(error.stack ? error.stack.split("\n").slice(0, 6).join("\n") : "");
  process.exitCode = 1;
});
