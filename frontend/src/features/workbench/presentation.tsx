/** 用户界面展示层：把后端状态转换成业务人员能读懂的标签和说明。
 *
 * 这里只做展示映射，不推断或改变任何业务结论。未知状态一律保守显示，
 * 不把未知、待复核或解析失败写成“支持”或“缺失”。
 */
import { Tag } from "antd";
import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import type { Bag, FileRecord, Job, Material, Ref } from "../../api/types";

export type Tone = "success" | "warning" | "danger" | "info" | "neutral";
export interface Meta {
  label: string;
  tone: Tone;
  hint?: string;
}

export const words: Record<string, string> = {
  // 项目与流程
  preparing: "准备资料",
  reviewing: "核验中",
  ready_in_scope: "范围内就绪",
  abandoned: "已放弃",
  archived: "已归档",
  projected: "已生成清单",
  no_requirements: "暂无已发布要求",
  // 复核 / 有效性
  pending: "待确认",
  confirmed: "已确认",
  stale: "需重新确认",
  current: "当前有效",
  unknown: "待确认",
  // 要求
  eligibility: "资格条件",
  disqualification: "否决项",
  scoring: "评分项",
  submission: "投标文件要求",
  delivery: "交付与履约",
  supplier: "供应商资格",
  commercial: "商务要求",
  evidence: "已有证明",
  response: "待编制响应",
  future_obligation: "未来履约",
  bid: "投标阶段",
  bidder: "投标人",
  tenderer: "招标人",
  purchaser: "采购人",
  consortium: "联合体",
  project_leader: "项目负责人",
  // 核验
  supported: "材料支持",
  partial: "部分支持",
  missing: "缺少材料",
  contradicted: "材料不符",
  needs_review: "需要人工复核",
  not_verified: "尚未核验",
  not_applicable: "不适用",
  pass: "满足",
  fail: "不满足",
  action_only: "待办事项",
  awaiting_material: "补充材料",
  awaiting_response: "编制响应",
  awaiting_clarification: "需要澄清",
  future_reminder: "履约提醒",
  ready_for_review: "等待复核",
  done: "已处理",
  // 材料 / 文件
  usable: "可使用",
  clear: "清晰可辨",
  unclear: "不够清晰",
  conflicting: "图文有冲突",
  failed: "识别失败",
  active: "有效版本",
  superseded: "已替换",
  disabled: "已停用",
  atomic: "独立材料",
  same_document: "同一文档",
  evidence_set: "同项目证据集",
  duplicate_views: "重复页面",
  performance_package: "业绩材料组",
  business_license: "营业执照",
  qualification_certificate: "资质证书",
  personnel_certificate: "人员证书",
  financial_report: "财务报告",
  performance_contract: "业绩合同",
  product_document: "产品资料",
  bank_credit_proof: "银行资信证明",
  tax_payment_proof: "纳税证明",
  social_security_proof: "社保证明",
  credit_query: "信用查询",
  performance_acceptance: "业绩验收",
  invoice: "发票",
  commitment: "承诺函",
  commercial_response: "商务响应",
  award_notice: "中标/成交公告",
  id_card: "身份证明",
  contract: "合同",
  acceptance: "验收报告",
  announcement: "公告",
  certificate: "证书",
  query: "查询结果",
  supporting: "辅助材料",
  other: "其他",
  // 页面来源
  native_text: "原文文字",
  ocr: "图片文字识别",
  visual_observation: "图像观察",
  manual_correction: "人工核对",
  page_markdown: "页面文字",
  // 任务
  queued: "排队中",
  running: "处理中",
  processing: "处理中",
  succeeded: "已完成",
  completed: "已完成",
  interrupted: "已中断",
  cancelled: "已取消",
  rechecking: "重新核验中",
  recheck_failed: "已替换，重检未完成",
  committed: "已切换",
  // 清单
  qualification: "资格性审查",
};

const META: Record<string, Meta> = {
  preparing: { label: "准备资料", tone: "info", hint: "可以继续上传文件或补充信息" },
  reviewing: { label: "核验中", tone: "warning", hint: "项目正在处理或等待人工确认" },
  ready_in_scope: { label: "范围内就绪", tone: "success", hint: "当前范围内的检查已完成" },
  abandoned: { label: "已放弃", tone: "neutral" },
  archived: { label: "已归档", tone: "neutral" },

  pending: { label: "待确认", tone: "warning" },
  confirmed: { label: "已确认", tone: "success" },
  stale: { label: "需重新确认", tone: "warning" },
  current: { label: "当前有效", tone: "success" },
  unknown: { label: "待确认", tone: "warning" },

  supported: { label: "材料支持", tone: "success", hint: "现有材料可以支持这项要求" },
  partial: { label: "部分支持", tone: "warning", hint: "只覆盖了这项要求的一部分" },
  missing: { label: "缺少材料", tone: "danger", hint: "还没有找到可用的证明材料" },
  contradicted: { label: "材料不符", tone: "danger", hint: "材料内容与要求不一致" },
  needs_review: { label: "需要人工复核", tone: "warning", hint: "已有材料或结论仍待人工确认" },
  not_verified: { label: "尚未核验", tone: "neutral" },
  not_applicable: { label: "不适用", tone: "neutral" },

  awaiting_material: { label: "补充材料", tone: "danger", hint: "需要补充证明材料" },
  awaiting_response: { label: "编制响应", tone: "info", hint: "需要编写投标响应内容" },
  awaiting_clarification: { label: "需要澄清", tone: "warning", hint: "还有来源、写法或适用范围问题需要人工确认" },
  future_reminder: { label: "履约提醒", tone: "info", hint: "属于中标后的履约事项" },
  ready_for_review: { label: "等待复核", tone: "warning" },
  done: { label: "已处理", tone: "success" },

  usable: { label: "可使用", tone: "success", hint: "识别信息已具备使用条件" },
  clear: { label: "清晰可辨", tone: "success" },
  unclear: { label: "不够清晰", tone: "warning" },
  conflicting: { label: "图文有冲突", tone: "danger" },
  failed: { label: "识别失败", tone: "danger" },
  active: { label: "有效版本", tone: "success" },
  superseded: { label: "已替换", tone: "neutral" },
  disabled: { label: "已停用", tone: "neutral" },
  pending_parse: { label: "待识别", tone: "neutral" },

  queued: { label: "排队中", tone: "info" },
  running: { label: "处理中", tone: "info" },
  processing: { label: "处理中", tone: "info" },
  succeeded: { label: "已完成", tone: "success" },
  completed: { label: "已完成", tone: "success" },
  interrupted: { label: "已中断", tone: "warning" },
  cancelled: { label: "已取消", tone: "neutral" },
  rechecking: { label: "重新核验中", tone: "info" },
  recheck_failed: { label: "已替换，重检未完成", tone: "warning" },
  committed: { label: "已切换", tone: "success" },

  native_text: { label: "原文文字", tone: "neutral" },
  ocr: { label: "图片文字识别", tone: "info" },
  visual_observation: { label: "图像观察", tone: "info" },
  manual_correction: { label: "人工核对", tone: "success" },
  page_markdown: { label: "页面文字", tone: "neutral" },

  qualification: { label: "资格性审查", tone: "info" },
  commercial: { label: "商务审查", tone: "info" },
};

export const label = (value: unknown) => {
  if (value == null || value === "") return "未填写";
  return words[String(value)] || String(value).replace(/_/g, " ");
};

export function metaOf(value: unknown, fallback = "其他"): Meta {
  const v = String(value ?? "");
  return META[v] || { label: fallback, tone: "neutral" };
}

export function Status({
  value,
  meta,
  children,
}: {
  value?: unknown;
  meta?: Meta;
  children?: ReactNode;
}) {
  const m = meta || metaOf(value);
  return (
    <Tag bordered={false} className={`status-tag tone-${m.tone}`}>
      <span className="status-dot" />
      {children || m.label}
    </Tag>
  );
}

export function projectStatus(value: unknown): Meta {
  return metaOf(value, "准备中");
}
export function checkStatus(value: unknown): Meta {
  return metaOf(value, "尚未核验");
}
export function actionStatus(value: unknown): Meta {
  return metaOf(value, "待处理");
}
export function reviewStatus(value: unknown): Meta {
  return metaOf(value, "未复核");
}
export function validityStatus(value: unknown): Meta {
  return metaOf(value, "有效期待确认");
}
export function materialStatus(value: unknown): Meta {
  return metaOf(value, "状态待确认");
}

export function fileStatus(file: FileRecord): Meta {
  if (file.active_state === "superseded") return { label: "已替换", tone: "neutral" };
  if (file.active_state === "disabled") return { label: "已停用", tone: "neutral" };
  if (file.parse_state === "failed") return { label: "识别失败", tone: "danger" };
  if (["queued", "running"].includes(file.parse_state)) return { label: "识别中", tone: "info" };
  if (file.parse_state === "partial") return { label: "部分识别", tone: "warning" };
  if (file.active_state === "pending") return { label: "待启用", tone: "warning" };
  if (file.parse_state === "succeeded") return { label: "已识别", tone: "success" };
  return { label: "待识别", tone: "neutral" };
}

export function jobStatus(value: unknown): Meta {
  return metaOf(value, "处理中");
}

export function sourceStatus(value: unknown): Meta {
  return metaOf(value, "来源");
}

export function materialType(value: unknown): string {
  return label(value);
}

/** 核验条件的原因来自模型/规则，展示时去掉内部判断维度，保留“能否确认”的意思。 */
export function conditionReason(value: unknown): string {
  const text = cleanText(value);
  if (!text) return "没有记录具体原因。";
  if (/^材料\s*\/\s*覆盖\s*\/\s*视觉事实仍待复核$/.test(text)) {
    return "现有材料还不能确认是否覆盖这一条，图片与文字也需要人工核对。";
  }
  if (/视觉事实|材料\/覆盖/.test(text)) {
    return "现有材料还不能确认是否覆盖这一条，需要人工核对。";
  }
  return text;
}

/** 核验下一步的原因可能来自规则字段；只保留业务人员能采取行动的那部分。 */
export function actionReasonText(value: unknown): string {
  const text = cleanText(value);
  if (!text) return "";
  if (/来源.*字段.*适用性|适用性.*(?:问题|不清)|字段.*适用性/.test(text)) {
    return "条款或材料还有不清楚的地方；先人工核对，必要时向招标人澄清。";
  }
  if (/受控词表|材料类型尚未映射|证据单位未就绪|候选材料/.test(text)) {
    return "系统暂时无法把这条要求对应到具体材料，需要人工核对或补充。";
  }
  if (/材料.*覆盖|视觉事实/.test(text)) return conditionReason(text);
  if (/仍需澄清|需要澄清|不明确/.test(text)) {
    return "还有不清楚的地方，需要人工确认或向招标人澄清。";
  }
  return userText(text) || "还有需要人工确认的信息。";
}

/** 去除面向开发者的 ID、内部术语和 JSON 痕迹；保留业务原意。 */
export function cleanText(text: unknown): string {
  if (text == null) return "";
  return String(text)
    .replace(/\b(BLK|MAT|DOC|REQ|JOB|CHK|SNAP|OP|IMG)-[0-9a-fA-F-]{8,}\b/g, "相关页面")
    .replace(/\bOCR\b/g, "图片文字识别")
    .replace(/\bmanifest\b/gi, "证据清单")
    .replace(/\bprovider\b/gi, "AI 服务")
    .replace(/\binput_revision\b/g, "项目版本")
    .replace(/\b[A-Za-z]+_[A-Za-z_]+\b/g, (m) => words[m] || m)
    .replace(/\s+/g, " ")
    .trim();
}

export function formatDate(value?: string | null, timezone?: string): string {
  if (!value) return "未设置";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "未设置";
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "long",
      day: "numeric",
      timeZone: timezone || undefined,
    }).format(d);
  } catch {
    return d.toLocaleDateString("zh-CN");
  }
}

export function formatDateTime(value?: string | null, timezone?: string): string {
  if (!value) return "未设置";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "未设置";
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      month: "long",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone: timezone || undefined,
    }).format(d);
  } catch {
    return d.toLocaleString("zh-CN");
  }
}

export function formatRelative(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const diff = Date.now() - d.getTime();
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (diff < minute) return "刚刚";
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`;
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`;
  if (diff < 7 * day) return `${Math.floor(diff / day)} 天前`;
  return formatDate(value);
}

/** 来源页码：以实际 PDF 页为主，页脚原印只作对照。 */
export function pageLabel(ref?: Pick<Ref, "page_index" | "printed_page_label"> | null): string {
  if (!ref) return "原文位置";
  const printed = ref.printed_page_label == null ? "" : String(ref.printed_page_label).trim().replace(/^P/i, "");
  if (ref.page_index != null) {
    return printed && printed !== String(ref.page_index) ? `第 ${ref.page_index} 页（原件页脚 ${printed}）` : `第 ${ref.page_index} 页`;
  }
  return printed ? `页脚 ${printed}` : "原文位置";
}

export function shortPageLabel(ref?: Pick<Ref, "page_index" | "printed_page_label"> | null): string {
  if (!ref) return "原文";
  if (ref.page_index != null) return `第 ${ref.page_index} 页`;
  const printed = ref.printed_page_label == null ? "" : String(ref.printed_page_label).trim().replace(/^P/i, "");
  return printed ? `页脚 ${printed}` : "原文";
}

export const FACT_LABELS: Record<string, string> = {
  document_number: "证书/文件编号",
  qualification_name: "资质名称",
  qualification_level: "资质等级",
  certificate_name: "证书名称",
  certificate_level: "证书等级",
  entity_name: "企业名称",
  person_name: "姓名",
  project_name: "项目名称",
  contract_subject: "合同标的",
  customer_name: "客户/采购人",
  contract_amount: "合同金额",
  sign_date: "签订日期",
  issue_date: "发证日期",
  expiry_date: "有效期至",
  issuer: "发证机关",
  acceptance_date: "验收日期",
  acceptance_result: "验收结论",
  invoice_number: "发票号码",
  invoice_amount: "发票金额",
  paid_amount: "已付金额",
  payment_period: "付款条件",
  delivery_date: "交付日期",
  award_amount: "中标金额",
  notice_date: "公告日期",
  notice_type: "公告类型",
  bank_name: "开户银行",
  proof_date: "证明日期",
  id_number: "证件号码",
  subject_match: "主体一致性",
  query_subject: "查询主体",
  query_item: "查询事项",
  query_item_code: "查询事项代码",
  query_result: "查询结果",
  query_result_text: "查询结果说明",
  query_result_code: "查询结果代码",
  query_time: "查询时间",
  query_time_visible: "查询时间是否可见",
  website: "查询网站",
  website_code: "网站标识",
};

export function fieldLabel(key: unknown): string {
  const k = String(key ?? "");
  return FACT_LABELS[k] || "其他信息";
}

export function readable(value: unknown): string {
  if (value == null || value === "") return "未识别";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "number") return String(value);
  if (Array.isArray(value)) {
    const items = value.map(readable).filter((v) => v !== "未识别");
    return items.length ? items.join("、") : "未识别";
  }
  if (typeof value === "object") {
    const items = Object.values(value as Bag)
      .map(readable)
      .filter((v) => v !== "未识别");
    return items.length ? items.join("；") : "已识别";
  }
  return String(value);
}

export function factValue(fact: Bag): string {
  const value = readable(fact.normalized_value ?? fact.raw_value);
  // 金额是用户最容易误读的字段：统一加千分位和币种，只格式化纯数字。
  if (/(?:amount|price)$/i.test(String(fact.field_key || "")) && /^[¥￥]?\s*[\d,，.]+$/.test(value)) {
    const amount = Number(value.replace(/[¥￥,，\s]/g, ""));
    if (Number.isFinite(amount)) {
      return `¥${amount.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }
  }
  return value;
}

const FACT_PRIORITY: Record<string, string[]> = {
  business_license: ["entity_name", "document_number", "issue_date", "expiry_date"],
  qualification_certificate: ["qualification_name", "qualification_level", "document_number", "expiry_date"],
  personnel_certificate: ["person_name", "certificate_name", "certificate_level", "expiry_date"],
  performance_contract: ["project_name", "customer_name", "contract_amount", "sign_date"],
  performance_acceptance: ["project_name", "acceptance_result", "acceptance_date"],
  invoice: ["invoice_number", "customer_name", "invoice_amount", "issue_date"],
  credit_query: ["query_subject", "query_item", "query_result", "query_time"],
  award_notice: ["project_name", "customer_name", "award_amount", "notice_date"],
  id_card: ["person_name", "id_number", "expiry_date"],
  bank_credit_proof: ["bank_name", "entity_name", "proof_date"],
};

export interface DisplayFact {
  key: string;
  label: string;
  value: string;
  ref?: Ref;
}

export function materialFacts(material: Material, limit = 4): DisplayFact[] {
  const facts = (material.facts || []).filter((f) => f && (f.normalized_value != null || f.raw_value != null));
  const preferred = FACT_PRIORITY[material.material_type] || [
    "entity_name",
    "person_name",
    "project_name",
    "document_number",
    "expiry_date",
    "issue_date",
    "contract_amount",
  ];
  const rank = (key: string) => {
    const i = preferred.indexOf(key);
    return i < 0 ? preferred.length + 1 : i;
  };
  const sorted = [...facts].sort((a, b) => rank(String(a.field_key)) - rank(String(b.field_key)));
  return sorted.slice(0, limit).map((f) => {
    const refs = (f.source_refs || f.visual_refs || []) as Ref[];
    return {
      key: String(f.field_key),
      label: fieldLabel(f.field_key),
      value: factValue(f),
      ref: refs[0],
    };
  });
}

export function materialSubject(material: Material): string {
  const facts = material.facts || [];
  const get = (key: string) => {
    const fact = facts.find((f) => f.field_key === key);
    return fact ? factValue(fact) : "";
  };
  return (
    get("entity_name") ||
    get("person_name") ||
    get("customer_name") ||
    get("contract_subject") ||
    "主体待核对"
  );
}

export function materialSummary(material: Material): string {
  const desc = userText(material.provenance?.description);
  if (desc) return desc;
  const facts = materialFacts(material, 2);
  return facts.length ? facts.map((f) => `${f.label}：${f.value}`).join("；") : "尚未提取到结构化信息，请查看原件核对。";
}

export function sourceMethod(value: unknown): string {
  return metaOf(value, "原文").label;
}

export function requirementTitle(req?: { title?: string } | null): string {
  return req?.title || "未命名要求";
}

/** 模型/管道诊断不是用户要处理的业务疑问，展示时统一过滤。
 * 只屏蔽明显的内部术语，保留无法判断的业务问题。
 */
const TECH_NOTE = /(原生文本|文本管道|管道表|分片|切片|block[\s_-]?id|bbox|schema|prompt|token|模型输出|未替换|产物|暂存|快照|事务|上游|枚举|内部集合)/i;

/** 单条错误/说明只有在不含内部术语时才直接展示，否则交给调用方使用业务化兜底文案。
 * 模型疑问里偶尔夹带“本批/兄弟项目模板”等开发说法，一并换成业务人员能理解的时间与对象。
 */
function normalizeNote(value: unknown): string {
  return cleanText(value)
    .replace(/该兄弟项目模板项/g, "这条模板要求")
    .replace(/这条模板要求不适用；请人工确认/g, "这条模板要求不适用，请人工确认。")
    .replace(/本批未给出/g, "本次整理没有找到")
    .replace(/本批/g, "本次整理")
    .replace(/兄弟项目/g, "其他项目")
    .replace(/字段/g, "信息项");
}

export function userText(value: unknown): string {
  const text = normalizeNote(value);
  return text && !TECH_NOTE.test(text) ? text : "";
}

export function userNotes(values?: unknown[]): string[] {
  const seen = new Set<string>();
  return (values || [])
    .map((value) => normalizeNote(value))
    .filter((text) => text && !TECH_NOTE.test(text))
    // 仅说明“识别值已按可见数字规范化”的提示没有行动价值；若同时提到差异/裁切则保留。
    .filter((text) => !(text.includes("已按可见数值规范化") && !/(差异|不一致|裁切|缺少|模糊|遮挡)/.test(text)))
    .filter((text) => {
      if (seen.has(text)) return false;
      seen.add(text);
      return true;
    });
}

export function friendlyError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return "内容刚被更新过，当前页面上的信息已不是最新。请刷新后重新提交。";
    if (error.status === 404) return "这条内容已不存在，可能已被替换或删除。请刷新后再看。";
    if (error.status === 413) return "文件太大，暂时无法上传。";
    if (error.status === 415) return "暂不支持这种文件格式。";
    if (error.status >= 500) return "服务暂时没有响应，请稍后再试。";
    const map: Record<string, string> = {
      INPUT_INVALID: "填写的内容不完整或格式不正确，请检查后重试。",
      VERSION_CONFLICT: "内容刚被更新过，请刷新后重新提交。",
      FILE_TOO_LARGE: "文件太大，暂时无法上传。",
      FILE_UNSUPPORTED: "暂不支持这种文件格式。",
      FILE_PARSE_FAILED: "文件没有成功识别，请检查文件是否完整，或换一份清晰的文件。",
      OCR_UNAVAILABLE: "图片文字识别服务暂时不可用，请稍后再试。",
      CONVERTER_UNAVAILABLE: "Word 转换服务暂时不可用，请上传 PDF 版本。",
      REQUIREMENT_UNCONFIRMED: "请先在“招标要求”中确认要核验的条款。",
      INPUT_NOT_READY: "材料还在处理中，请等识别完成后再操作。",
      AI_NOT_CONFIGURED: "AI 服务尚未配置，请联系管理员。",
      AI_OUTPUT_INVALID: "AI 这次返回的内容没有通过校验，请重试。",
      RESOURCE_NOT_FOUND: "这条内容已不存在，请刷新后重试。",
      IDEMPOTENCY_CONFLICT: "这次操作已经提交过，请刷新查看结果。",
      FEATURE_NOT_AVAILABLE: "这个功能暂未开放。",
      MATERIAL_RELATION_INVALID: "材料关系不成立，请检查所选材料。",
    };
    if (map[error.code]) return map[error.code];
    if (error.message && /[\u4e00-\u9fa5]/.test(error.message)) {
      const message = userText(error.message);
      if (message) return message;
    }
    return "操作没有完成，请稍后再试。";
  }
  if (error instanceof TypeError) return "网络连接中断，请检查网络后重试。";
  const named = error as { name?: string };
  if (named?.name === "TimeoutError" || named?.name === "AbortError") return "操作等待时间过长，请稍后重试。";
  return "操作没有完成，请稍后再试。";
}

export function jobKind(value: unknown): string {
  const map: Record<string, string> = {
    parse: "文件识别",
    extract_requirements: "招标要求提取",
    extract_materials: "材料识别",
    verify: "逐项核验",
    supplement: "补充或替换材料",
    export: "导出",
  };
  return map[String(value)] || "后台处理";
}

export function jobStage(value: unknown): string {
  const map: Record<string, string> = {
    extracting: "正在提取要求",
    verifying: "正在逐项核验",
    reconciling: "正在合并跨章节内容",
    publishing: "正在保存结果",
    multimodal_extraction: "正在理解材料图像",
    multimodal_file: "正在识别材料页",
    parse_cached: "复用已识别文件",
    parse: "正在识别文件",
    recheck: "正在重新核验",
    extract: "正在识别新材料",
  };
  return map[String(value)] || "正在处理";
}

export function jobProgress(job: Job): string {
  const p = job.progress || {};
  const unit = job.kind === "parse" ? "页" : job.kind === "verify" ? "项" : "";
  if (job.state === "succeeded") {
    // 材料识别按批次计数（常见 1/1）对用户没有信息量；只在页/项这类可核对单位上保留数量。
    if (p.planned && (job.kind === "parse" || job.kind === "verify")) {
      return `已完成 ${p.planned} ${unit}`;
    }
    return "已完成";
  }
  if (["failed", "interrupted"].includes(job.state)) return "没有完成";
  if (job.state === "queued") return "排队中";
  const stage = jobStage(p.stage);
  if (unit && p.planned != null && p.completed != null) {
    return `${stage} · 已完成 ${p.completed}/${p.planned} ${unit}`;
  }
  return stage;
}

export function isActiveJob(job: Job): boolean {
  return ["queued", "running"].includes(job.state);
}

export interface CheckDisplay {
  meta: Meta;
  review: Meta;
  validity: Meta;
  action: Meta;
  explanation: string;
  isActionOnly: boolean;
  result?: Bag;
}

/** 一条核验记录的业务结论、有效性和下一步分别解释，互不替代。 */
export function checkView(item: Bag): CheckDisplay {
  const result = item?.result as Bag | undefined;
  const state = result?.check_state;
  const action = actionStatus(item?.action_state);
  const review = reviewStatus(item?.review_state);
  const validity = validityStatus(item?.validity);
  let meta: Meta;
  let explanation: string;
  if (state) {
    meta = checkStatus(state);
    const map: Record<string, string> = {
      supported: "现有材料可以支持这项要求，最终仍以人工判断为准。",
      partial: "现有材料只覆盖了一部分条件，还需要补充或人工确认。",
      missing: "还没有找到可用的证明材料，建议按提示补充。",
      contradicted: "材料内容与要求不一致，请核对原件或补充说明。",
      needs_review: "已经找到相关材料，但识别信息或证据仍待人工确认。",
      not_verified: "这条要求还没有形成核验结果。",
      not_applicable: "这项要求不适用于当前项目。",
    };
    explanation = map[String(state)] || "这条结果还需要人工确认。";
  } else {
    meta = action;
    const map: Record<string, string> = {
      awaiting_material: "需要补充证明材料后才能判断。",
      awaiting_response: "这项要求需要编写投标响应内容，不是资格材料缺失。",
      awaiting_clarification: "条款本身存在疑问，建议先澄清再核验。",
      future_reminder: "这是中标后的履约事项，当前不按资格失败处理。",
      ready_for_review: "结论已经形成，等待人工复核。",
      done: "这项要求已处理。",
    };
    explanation = map[String(item?.action_state)] || "这项要求还需要继续处理。";
  }
  if (item?.validity === "stale") {
    explanation = "项目内容变化后，旧结果已不作为当前结论，需要重新核验。";
  }
  return { meta, review, validity, action, explanation, isActionOnly: !state, result };
}
