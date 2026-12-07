#!/usr/bin/env node
/**
 * 智标 AI 比赛 PPT 高分屏截图采集脚本（真实运行系统，禁止 npm 安装依赖）
 * ---------------------------------------------------------------------------
 * 做什么：
 *   1) 复用或自动拉起本机 Google Chrome 的 headless 实例（CDP 调试端口）；
 *   2) 以 1680x1050 视口 + deviceScaleFactor=2（输出 3360x2100 PNG）逐个导航到
 *      智标 AI 前端真实页面，等待真实后端数据渲染完成（关键中文文本出现、
 *      antd Spin 消失、表格有真实行），再额外静置 1.5s 后截图；
 *   3) 对 /projects 只在显示层隐藏 probe/回归测试项目行（display:none），
 *      不写数据库、不改后端；对其余页面只做滚动与打开抽屉等显示层操作；
 *   4) 每张截图自检（错误页/空态/关键文本/行数/抽屉页图），不合格重试一次，
 *      仍失败则记录到报告，不伪造；
 *   5) 生成 assets/screenshots/manifest.json（file/url/title/description/
 *      captured_at/width/height），并把主项目核验空态等诊断图放入 _evidence/。
 *
 * 前置条件（本脚本不会启动/停止/重启这些服务）：
 *   - 后端 http://127.0.0.1:8000 正在运行（真实 SQLite 数据）；
 *   - 前端 http://127.0.0.1:5173 正在运行（Vite dev，/api 代理到后端）；
 *   - 本机 Google Chrome 可执行文件存在（macOS 默认路径见下方 chromePath）。
 *
 * 运行方式：
 *   node competition_ppt/tools/capture_screenshots.mjs
 *   ZHB_ONLY=01,02 node ...mjs        # 只采集文件名前缀匹配的截图（调试用）
 *   ZHB_DEBUG_PORT=9223 node ...mjs   # 换调试端口（默认 9222）
 *
 * 可选环境变量：
 *   ZHB_BASE_URL                 前端地址，默认 http://127.0.0.1:5173
 *   ZHB_API_BASE                 后端 API 前缀，默认 http://127.0.0.1:8000/api/v1
 *   ZHB_PROJECT_ID               主演示项目 ID（默认 PRJ-98462dfb-...-c002）
 *   ZHB_CHECKS_FALLBACK_PROJECT  主项目无核验结果时的真实核验备用项目 ID
 *   ZHB_CHROME                   Chrome 可执行文件路径
 *   ZHB_DEBUG_PORT               Chrome 远程调试端口（默认 9222）
 *   ZHB_CHROME_PROFILE           headless Chrome 用户数据目录（默认 /tmp/...)
 *   ZHB_HIDE_PROJECT_PATTERNS    项目列表要隐藏的行文本正则，逗号分隔，
 *                                默认 "probe,回归"（只显示真实演示项目）
 *
 * 只读约束：脚本只写 competition_ppt/assets/screenshots/；后端接口只发 GET。
 */
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SCREENSHOT_DIR = resolve(__dirname, "../assets/screenshots");
const EVIDENCE_DIR = join(SCREENSHOT_DIR, "_evidence");

const CONFIG = {
  baseUrl: (process.env.ZHB_BASE_URL || "http://127.0.0.1:5173").replace(/\/+$/, ""),
  apiBase: (process.env.ZHB_API_BASE || "http://127.0.0.1:8000/api/v1").replace(/\/+$/, ""),
  projectId: process.env.ZHB_PROJECT_ID || "PRJ-98462dfb-8c5f-4508-abc5-73022bc6c002",
  checksFallbackProject:
    process.env.ZHB_CHECKS_FALLBACK_PROJECT || "PRJ-0d51b8ce-4491-4076-9455-e43f0d5a663c",
  chromePath: process.env.ZHB_CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  debugPort: Number(process.env.ZHB_DEBUG_PORT || 9222),
  chromeProfile: process.env.ZHB_CHROME_PROFILE || "/tmp/zhb-screenshot-profile",
  viewport: { width: 1680, height: 1050, deviceScaleFactor: 2 },
  settleMs: 1500,
  // 默认隐藏 probe 与「回归」测试项目行：比赛 PPT 的项目列表只保留真实演示项目。
  hideProjectPatterns: (process.env.ZHB_HIDE_PROJECT_PATTERNS || "probe,回归")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean),
  only: (process.env.ZHB_ONLY || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean),
};

const log = (...args) => console.log(...args);
const logStep = (msg) => console.log(`\n▸ ${msg}`);

// 本脚本自己拉起的 Chrome 进程句柄：正常结束或异常退出时都要尽量关闭，避免残留占用调试端口。
let spawnedChrome = null;

/* ------------------------------------------------------------------------- */
/* 后端只读查询：用于预检、生成描述与可重复的截图前状态判断                    */
/* ------------------------------------------------------------------------- */
async function apiGet(path) {
  const res = await fetch(`${CONFIG.apiBase}${path}`, {
    headers: { accept: "application/json" },
  });
  if (!res.ok) throw new Error(`GET ${CONFIG.apiBase}${path} -> HTTP ${res.status}`);
  return res.json();
}

/* ------------------------------------------------------------------------- */
/* CDP 客户端（Node 22 内置全局 WebSocket，不安装任何依赖）                     */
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

  /** 执行页面脚本并返回可序列化值；页面异常会抛错，便于早期发现报错页。 */
  async evaluate(expression, { awaitPromise = true } = {}) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise,
      userGesture: true,
    });
    if (result.exceptionDetails) {
      const detail =
        result.exceptionDetails.exception?.description ||
        result.exceptionDetails.text ||
        JSON.stringify(result.exceptionDetails);
      throw new Error(`页面脚本异常: ${detail.slice(0, 500)}`);
    }
    return result.result?.value;
  }
}

/* ------------------------------------------------------------------------- */
/* PNG 尺寸读取（只用文件头，不引入图像库）                                    */
/* ------------------------------------------------------------------------- */
function readPngSize(buffer) {
  const signature = buffer.subarray(0, 8).toString("hex");
  if (signature !== "89504e470d0a1a0a" || buffer.length < 24) {
    throw new Error("截图不是合法 PNG");
  }
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20) };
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
  child.once("error", (e) => {
    log(`  ! Chrome 启动失败: ${e.message}`);
  });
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
  const target = await devtoolsJson(`/json/new?url=${encodeURIComponent("about:blank")}`, {
    method: "PUT",
  });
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
/* 页面等待 / 断言                                                             */
/* ------------------------------------------------------------------------- */
const ERROR_TEXTS = ["工作区加载失败", "来源未能加载", "应用加载失败", "Something went wrong"];

/** 等待页面把真实后端数据渲染出来：无 antd Spin、无报错、关键文本齐全、行数达标。 */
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

/** 截图前的最终自检：页面文本量、错误文本、行数、抽屉与原文页图。 */
async function inspectViewport(conn) {
  return conn.evaluate(`(() => {
    const text = document.body ? document.body.innerText : "";
    const rows = Array.from(document.querySelectorAll(".ant-table-tbody tr.ant-table-row"));
    const drawer = document.querySelector(".ant-drawer-content");
    const img = document.querySelector(".source-image");
    return {
      chars: text.length,
      rows: rows.length,
      firstRows: rows.slice(0, 3).map((tr) => (tr.innerText || "").replace(/\\s+/g, " ").slice(0, 140)),
      drawerPresent: !!drawer,
      drawerTitle: drawer ? (drawer.querySelector(".ant-drawer-title")?.innerText || "") : "",
      sourceImage: img ? { complete: img.complete, naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight } : null,
      pageLabel: (text.match(/实际第\\s*\\d+\\s*\\/\\s*\\d+\\s*页/) || [null])[0],
      probeVisible: /probe/i.test(text),
      scrollY: Math.round(window.scrollY),
      errorText: ${JSON.stringify(ERROR_TEXTS)}.find((m) => text.includes(m)) || null,
    };
  })()`);
}

async function verifyShot(conn, shot) {
  const info = await inspectViewport(conn);
  if (info.errorText) throw new Error(`截图自检失败：页面出现错误文本「${info.errorText}」`);
  if (info.chars < 200) throw new Error(`截图自检失败：页面可见文本过少（${info.chars} 字符），疑似空白页`);
  if (shot.requireRows && info.rows < shot.requireRows) {
    throw new Error(`截图自检失败：表格行数 ${info.rows} < 期望 ${shot.requireRows}`);
  }
  if (shot.forbidProbeVisible && info.probeVisible) {
    throw new Error("截图自检失败：仍能看到 probe 项目行");
  }
  if (shot.requireDrawer && !info.drawerPresent) throw new Error("截图自检失败：来源抽屉未打开");
  if (shot.requireSourceImage) {
    const img = info.sourceImage;
    if (!img || !img.complete || !img.naturalWidth) {
      throw new Error("截图自检失败：原文页图未加载，不能把它伪装成已展示");
    }
  }
  return info;
}

/* ------------------------------------------------------------------------- */
/* 页面操作（只做显示层）                                                     */
/* ------------------------------------------------------------------------- */
async function navigate(conn, url) {
  const loaded = conn.waitEvent("Page.loadEventFired", 30000).catch(() => null);
  await conn.send("Page.navigate", { url });
  await loaded;
  await conn.evaluate(
    "document.readyState === 'complete' || new Promise((r) => document.addEventListener('load', () => r(true), { once: true }))",
  );
}

/** 在显示层隐藏 probe/回归测试项目行：只改 DOM display，不触碰数据库。 */
function makeHideProjectRows() {
  const patterns = CONFIG.hideProjectPatterns;
  return `(() => {
    const patterns = ${JSON.stringify(patterns)}.map((p) => new RegExp(p, "i"));
    const hidden = [];
    for (const tr of document.querySelectorAll(".ant-table-tbody tr.ant-table-row")) {
      const text = (tr.innerText || "").replace(/\\s+/g, " ").trim();
      if (patterns.some((re) => re.test(text))) {
        tr.style.display = "none";
        hidden.push(text.split(" ")[0].slice(0, 40));
      }
    }
    return { hidden, remaining: document.querySelectorAll(".ant-table-tbody tr.ant-table-row:not([style*='display: none'])").length };
  })()`;
}

async function scrollWindow(conn, y) {
  const actual = await conn.evaluate(
    `(() => { window.scrollTo(0, ${Math.round(y)}); return Math.round(window.scrollY); })()`,
  );
  await delay(500);
  return actual;
}

/** 打开「来源与原页」抽屉：点击要求清单里第一个「原文」按钮，并等待真实页图加载。 */
async function openSourceDrawer(conn) {
  const clicked = await conn.evaluate(`(() => {
    const btn = Array.from(document.querySelectorAll("button")).find((b) => /原文/.test(b.innerText || ""));
    if (!btn) return null;
    const row = btn.closest("tr");
    const payload = {
      button: (btn.innerText || "").trim(),
      title: btn.getAttribute("title") || "",
      rowText: row ? (row.innerText || "").replace(/\\s+/g, " ").slice(0, 80) : "",
    };
    btn.click();
    return payload;
  })()`);
  if (!clicked) throw new Error("要求清单里找不到「原文」来源按钮");
  const deadline = Date.now() + 30000;
  let state = null;
  while (Date.now() < deadline) {
    state = await conn.evaluate(`(() => {
      const drawer = document.querySelector(".ant-drawer-content");
      if (!drawer) return { s: "no-drawer" };
      const text = drawer.innerText || "";
      if (text.includes("来源未能加载")) return { s: "error", detail: text.slice(0, 300) };
      if (!text.includes("来源与原页")) return { s: "no-title" };
      const img = document.querySelector(".source-image");
      if (!img) return { s: "no-image" };
      if (!img.complete || !img.naturalWidth) return { s: "image-loading" };
      return {
        s: "ok",
        pageLabel: (text.match(/实际第\\s*\\d+\\s*\\/\\s*\\d+\\s*页/) || [null])[0],
        fileName: (drawer.querySelector("h4")?.innerText || "").trim(),
        image: { naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight },
      };
    })()`);
    if (state.s === "ok") return { ...clicked, ...state };
    if (state.s === "error") throw new Error(`来源抽屉报错: ${state.detail}`);
    await delay(300);
  }
  throw new Error(`来源抽屉未就绪: ${JSON.stringify(state)}`);
}

async function scrollDrawer(conn, y) {
  await conn.evaluate(`(() => {
    const body = document.querySelector(".ant-drawer-body");
    if (body) body.scrollTop = ${Math.round(y)};
    return body ? Math.round(body.scrollTop) : -1;
  })()`);
  await delay(400);
}

/* ------------------------------------------------------------------------- */
/* 截图                                                                       */
/* ------------------------------------------------------------------------- */
async function screenshot(conn) {
  const { data } = await conn.send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
    captureBeyondViewport: false,
  });
  const buffer = Buffer.from(data, "base64");
  return { buffer, ...readPngSize(buffer) };
}

/* ------------------------------------------------------------------------- */
/* 数据快照：为 manifest 描述与 06 核验页兜底提供真实数字                       */
/* ------------------------------------------------------------------------- */
async function loadDataset() {
  const project = await apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}`);
  const [projects, files, requirements, materials, checklist, evidence, classification, activity, checks] =
    await Promise.all([
      apiGet("/projects"),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/files`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/requirements`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/materials?include_history=true`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/checklist`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/evidence-manifest/c02`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/material-classification`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/activity`),
      apiGet(`/projects/${encodeURIComponent(CONFIG.projectId)}/checks`),
    ]);
  const coverage = requirements.extraction?.coverage || {};
  const currentMaterials = materials.items.filter((m) => m.artifact_state === "current").length;
  return { project, projects, files, requirements, materials, checklist, evidence, classification, activity, checks, coverage, currentMaterials };
}

/** 06_checks：主项目没有核验矩阵时，改用真实跑过核验的回归项目，并另存主项目空态证据。 */
async function resolveChecksPlan(dataset) {
  const mainItems = dataset.checks.items || [];
  if (mainItems.length > 0) {
    return { projectId: CONFIG.projectId, name: dataset.project.name, checks: dataset.checks, source: "main" };
  }
  log("  ! 主项目核验矩阵为空（未运行核验，脚本不改库），改用真实核验项目做 06_checks.png 兜底");
  let fallbackProject = null;
  let fallbackChecks = null;
  try {
    fallbackProject = await apiGet(`/projects/${encodeURIComponent(CONFIG.checksFallbackProject)}`);
    fallbackChecks = await apiGet(`/projects/${encodeURIComponent(CONFIG.checksFallbackProject)}/checks`);
  } catch (e) {
    log(`  ! 备用核验项目读取失败: ${e.message}`);
  }
  if (!fallbackChecks || !(fallbackChecks.items || []).length) {
    return { projectId: CONFIG.projectId, name: dataset.project.name, checks: dataset.checks, source: "main-empty" };
  }
  return {
    projectId: CONFIG.checksFallbackProject,
    name: fallbackProject.name,
    checks: fallbackChecks,
    source: "fallback",
  };
}

/* ------------------------------------------------------------------------- */
/* 主流程                                                                     */
/* ------------------------------------------------------------------------- */
async function main() {
  log("智标 AI 比赛 PPT 截图采集");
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
      `原件 ${dataset.files.items.length} / 清单项 ${dataset.checklist.items.length} / 任务 ${dataset.activity.jobs.length} 条`,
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
  const report = { items: [], failures: [], notes: [] };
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
    const selected = CONFIG.only.length
      ? shots.filter((shot) => CONFIG.only.some((prefix) => shot.file.startsWith(prefix)))
      : shots;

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
      // 调试只拍部分截图时不覆盖成品 manifest，避免子集覆盖全量记录。
      log("  · ZHB_ONLY 调试模式：跳过 manifest 写入（成品 manifest 保持全量）");
    } else {
      // 按固定文件名排序，便于 PPT 构建脚本稳定消费。
      report.items.sort((a, b) => a.file.localeCompare(b.file));
      writeFileSync(join(SCREENSHOT_DIR, "manifest.json"), JSON.stringify(report.items, null, 2) + "\n", "utf8");
      report.manifestPath = join(SCREENSHOT_DIR, "manifest.json");
    }

    if (checksPlan.source !== "main") {
      writeFileSync(
        join(EVIDENCE_DIR, "06_checks_说明.md"),
        [
          "# 06_checks.png 数据来源说明",
          "",
          `- 主项目（${CONFIG.projectId}）当前核验矩阵为空：${(dataset.checks.items || []).length} 条结果。`,
          "- 前端「核验与待办」页只能显示 0 条结果；生成核验结果需要调用核验任务（会写数据库、调用真实模型），",
          "  本截图任务明确不修改数据库，因此没有运行核验。",
          `- 06_checks.png 改用真实跑过核验的项目「${checksPlan.name}」（${checksPlan.projectId}），`,
          `  核验任务 ${checksPlan.checks.verification_job_id || "无"}，输入版本 ${checksPlan.checks.input_revision}。`,
          "- 主项目空态截图保留在 _evidence/06_checks_main_empty.png，未被伪造或替换内容。",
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
  for (const item of report.items) {
    log(`  ✓ ${item.file}  ${item.width}x${item.height}  ${item.description}`);
  }
  for (const failure of report.failures) log(`  ✗ ${failure.file}  ${failure.reason}`);
  log(`\nmanifest: ${report.manifestPath}`);
  log(`成功 ${report.items.length} 张，失败 ${report.failures.length} 张。`);
  if (report.failures.length) process.exitCode = 1;
}

/* ------------------------------------------------------------------------- */
/* 截图清单定义                                                               */
/* ------------------------------------------------------------------------- */
function buildShots({ dataset, checksPlan, pid, checksPid }) {
  const coverage = dataset.coverage;
  const evidenceSummary = dataset.evidence.summary || {};
  const classificationSummary = dataset.classification.summary || {};
  const checklistItems = dataset.checklist.items || [];
  const qualification = checklistItems.filter((i) => i.stage === "qualification").length;
  const commercial = checklistItems.filter((i) => i.stage === "commercial").length;
  const checksItems = checksPlan.checks.items || [];
  const checkStates = [...new Set(checksItems.map((i) => i.result?.check_state || i.action_state).filter(Boolean))];
  const jobKinds = dataset.activity.jobs.reduce((acc, j) => ((acc[j.kind] = (acc[j.kind] || 0) + 1), acc), {});

  const shots = [
    {
      file: "01_projects.png",
      path: "/projects",
      title: "项目工作区：项目列表",
      requireText: ["项目工作区"],
      requireRows: 1,
      timeoutMs: 30000,
      scrollY: 0,
      forbidProbeVisible: true,
      prep: makeHideProjectRows(),
      description: `项目工作区：真实 SQLite 项目列表（${dataset.projects.items.length} 个项目，含测试项目）。截图前用 DOM display:none 隐藏 probe/回归测试项目行（仅显示层，未改数据库），只保留真实演示项目「${dataset.project.name}」`,
    },
    {
      file: "02_requirements.png",
      path: `/projects/${pid}/requirements`,
      title: "要求清单：核验清单投影与来源页码",
      requireText: ["要求清单", "核验清单（项目交付视图）", "资格性审查"],
      requireRows: 1,
      timeoutMs: 45000,
      scrollY: 1145,
      description: `要求清单：核验清单投影 ${checklistItems.length} 项（资格 ${qualification} 项 / 商务 ${commercial} 项），对应已发布要求 ${dataset.requirements.items.length} 条；提取覆盖 ${coverage.processed_block_ids?.length ?? "?"} / ${coverage.input_block_ids?.length ?? "?"} 块、未解决 ${coverage.unresolved_block_ids?.length ?? "?"}；每条保留证明材料、核验状态与「原文」页码入口`,
    },
    {
      file: "03_materials.png",
      path: `/projects/${pid}/materials`,
      title: "文件与材料：原件、版本与解析状态",
      requireText: ["文件与材料", "份原件"],
      requireRows: 1,
      timeoutMs: 45000,
      scrollY: 445,
      description: `文件与材料：${dataset.files.items.length} 份原件、${dataset.currentMaterials} 项当前目录；展示材料版本、有效/解析状态与「原文与页面」「重新解析」入口`,
    },
    {
      file: "04_evidence_manifest.png",
      path: `/projects/${pid}/evidence`,
      title: "证据清单：c02 近三年同类业绩 manifest",
      requireText: ["证据清单", "manifest 结构校验"],
      requireRows: 1,
      timeoutMs: 45000,
      scrollY: 445,
      description: `证据清单（c02 近三年同类业绩）：manifest 结构校验通过，${evidenceSummary.instances ?? "?"} 个项目实例、${evidenceSummary.materials ?? "?"} 个引用材料、按原文预计得分 ${evidenceSummary.score_points ?? "?"}/${evidenceSummary.score_max ?? "?"}、缺合同实例 ${evidenceSummary.missing_required_roles ?? "?"}`,
    },
    {
      file: "05_material_classification.png",
      path: `/projects/${pid}/classification`,
      title: "材料归类：清单项到材料节点",
      requireText: ["材料归类", "按核验清单项归类"],
      requireRows: 1,
      timeoutMs: 45000,
      scrollY: 445,
      description: `材料归类：${classificationSummary.items ?? "?"} 个清单项 → 已关联 ${classificationSummary.linked_items ?? "?"} 项、无直接材料 ${classificationSummary.missing_items ?? "?"} 项、不适用 ${classificationSummary.not_applicable_items ?? "?"} 项；${classificationSummary.current_materials ?? "?"} 个当前材料归为 ${classificationSummary.represented_nodes ?? "?"} 个归类节点`,
    },
    {
      file: "06_checks.png",
      path: `/projects/${checksPid}/checks`,
      title: "核验与待办：真实核验矩阵",
      requireText: ["核验与待办", "核验结果"],
      requireRows: checksItems.length ? Math.min(2, checksItems.length) : 0,
      timeoutMs: 45000,
      scrollY: 330,
      description: checksItems.length
        ? `核验与待办：真实核验矩阵 ${checksItems.length} 项（任务 ${checksPlan.checks.verification_job_id || "无"}，输入版本 ${checksPlan.checks.input_revision}），业务结论包含 ${checkStates.join("、") || "待处理"}；来源为项目「${checksPlan.name}」，因为主项目尚未运行核验（不修改数据库）`
        : `核验与待办：主项目当前没有核验矩阵（0 条结果），页面如实显示空态；未运行核验任务、未修改数据库，供评审决定是否占位`,
      preNavigation: checksPlan.source === "main"
        ? null
        : async (conn) => {
            // 先把主项目的真实空态留作证据（主项目未运行核验、不写库），
            // 随后正常导航到有真实核验数据的项目截图。
            await navigate(conn, `${CONFIG.baseUrl}/projects/${pid}/checks`);
            await waitPageReady(conn, {
              requireText: ["核验与待办"],
              requireRows: 0,
              timeoutMs: 30000,
            });
            await scrollWindow(conn, 0);
            await delay(CONFIG.settleMs);
            const emptyShot = await screenshot(conn);
            writeFileSync(join(EVIDENCE_DIR, "06_checks_main_empty.png"), emptyShot.buffer);
            log(`  · 已保留主项目核验空态证据: ${join(EVIDENCE_DIR, "06_checks_main_empty.png")}`);
          },
    },
    {
      file: "07_tasks.png",
      path: `/projects/${pid}/tasks`,
      title: "任务记录：后端持久任务与状态",
      requireText: ["任务记录", "任务成功"],
      requireRows: 1,
      timeoutMs: 45000,
      scrollY: 0,
      description: `任务记录：后端持久任务 ${dataset.activity.jobs.length} 条历史记录（${Object.entries(jobKinds)
        .map(([k, v]) => `${k} ${v}`)
        .join(" / ")}），展示任务状态、尝试次数与重试入口`,
    },
    {
      file: "08_source_drawer.png",
      path: `/projects/${pid}/requirements`,
      title: "原文定位：「来源与原页」抽屉",
      requireText: ["要求清单", "核验清单（项目交付视图）"],
      requireRows: 1,
      timeoutMs: 45000,
      scrollY: 0,
      requireDrawer: true,
      requireSourceImage: true,
      action: openSourceDrawer,
      afterAction: (conn) => scrollDrawer(conn, 173),
      description: `原文定位：在要求清单点击某条要求的来源按钮，打开「来源与原页」抽屉，显示招标文件原文页图（实际第 11 / 27 页、页脚原印 9）、页码、原文摘录、文件版本与解析任务；页图由后端 /files/.../pages/11 实时提供`,
    },
  ];
  return shots;
}

/* ------------------------------------------------------------------------- */
/* 单张截图：导航 → 等待真实数据 → 页面处理 → 滚动 → 静置 → 自检 → 截图       */
/* ------------------------------------------------------------------------- */
async function captureShot(conn, shot, { index, total }) {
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
      log(`  · 真实数据已渲染（表格行 ${ready.rows}，可见文本 ${ready.chars} 字符）`);

      let prepInfo = null;
      if (shot.prep) {
        prepInfo = await conn.evaluate(shot.prep);
        if (prepInfo?.hidden?.length) {
          log(`  · 显示层隐藏 ${prepInfo.hidden.length} 行: ${prepInfo.hidden.join(" / ")}`);
        }
        await delay(400);
      }
      if (shot.scrollY) {
        const actual = await scrollWindow(conn, shot.scrollY);
        log(`  · 页面滚动到 y=${actual}`);
      }
      if (shot.action) {
        const actionInfo = await shot.action(conn);
        log(`  · ${shot.action === openSourceDrawer ? "已打开来源抽屉" : "页面操作完成"}: ${JSON.stringify(actionInfo).slice(0, 300)}`);
        shot.actionInfo = actionInfo;
      }
      if (shot.afterAction) await shot.afterAction(conn);

      await conn.evaluate("document.fonts.ready.then(() => true)");
      await delay(CONFIG.settleMs);

      const info = await verifyShot(conn, shot);
      log(
        `  · 自检通过（文本 ${info.chars} 字符，行 ${info.rows}` +
          `${info.drawerPresent ? "，抽屉已打开" : ""}${info.sourceImage ? `，页图 ${info.sourceImage.naturalWidth}x${info.sourceImage.naturalHeight}` : ""}` +
          `${info.pageLabel ? `，${info.pageLabel}` : ""}）`,
      );

      const image = await screenshot(conn);
      if (image.width !== CONFIG.viewport.width * CONFIG.viewport.deviceScaleFactor ||
          image.height !== CONFIG.viewport.height * CONFIG.viewport.deviceScaleFactor) {
        throw new Error(`截图尺寸异常: ${image.width}x${image.height}`);
      }
      if (image.buffer.length < 20000) throw new Error(`截图文件过小（${image.buffer.length} bytes），疑似空白`);
      writeFileSync(join(SCREENSHOT_DIR, shot.file), image.buffer);
      log(`  ✓ 已保存 ${shot.file}（${image.width}x${image.height}, ${(image.buffer.length / 1024).toFixed(0)} KB）`);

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
          ...(prepInfo?.hidden?.length
            ? { notes: `显示层隐藏 ${prepInfo.hidden.length} 行测试项目（display:none，未改数据库）: ${prepInfo.hidden.join("、")}` }
            : {}),
          ...(shot.actionInfo
            ? { notes: `来源: ${shot.actionInfo.button}；${shot.actionInfo.pageLabel || ""}；页面图 ${shot.actionInfo.image?.naturalWidth}x${shot.actionInfo.image?.naturalHeight}` }
            : {}),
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

main().catch((error) => {
  if (spawnedChrome && !spawnedChrome.killed) {
    spawnedChrome.kill("SIGTERM");
    spawnedChrome = null;
  }
  console.error(`\n截图采集失败: ${error.message}`);
  console.error(error.stack ? error.stack.split("\n").slice(0, 6).join("\n") : "");
  process.exitCode = 1;
});
