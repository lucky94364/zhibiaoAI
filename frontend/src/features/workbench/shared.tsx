import { createContext, useContext, useState } from "react";
import { Alert, Button, Empty, Space, Tag } from "antd";
import { ApiError, intentKey, write } from "../../api/client";
import type {
  Activity,
  Bag,
  Capabilities,
  ChecklistProjection,
  FileRecord,
  Material,
  Matrix,
  Project,
  Ref,
  Requirement,
} from "../../api/types";
export const words: Record<string, string> = {
  pending: "待处理",
  active: "有效版本",
  superseded: "历史版本",
  disabled: "已停用",
  processing: "处理中",
  queued: "排队中",
  running: "执行中",
  succeeded: "任务成功",
  failed: "失败",
  interrupted: "已中断",
  cancelled: "已取消",
  completed: "操作完成",
  committed: "已切换",
  rechecking: "重检中",
  recheck_failed: "已切换 · 重检失败",
  confirmed: "已复核",
  stale: "已过期",
  current: "当前",
  supported: "支持",
  contradicted: "不支持",
  missing: "缺少证明",
  partial: "不完整",
  needs_review: "待复核",
  usable: "可用",
  unknown: "未知",
  supplier: "供应商",
  qualification: "资格性审查",
  commercial: "商务",
  eligibility: "资格",
  disqualification: "否决",
  scoring: "评分",
  submission: "递交",
  delivery: "交付",
  evidence: "已有证明",
  response: "待编制响应",
  future_obligation: "未来履约",
  bid: "投标阶段",
  awaiting_material: "待补材料",
  awaiting_response: "待响应",
  future_reminder: "履约提醒",
  awaiting_clarification: "待澄清",
  ready_for_review: "待复核",
  done: "已处理",
  action_only: "待办条目",
  preparing: "准备中",
  reviewing: "复核中",
  ready_in_scope: "范围内就绪",
  abandoned: "已放弃",
  archived: "已归档",
  computed: "本次计算",
  reused: "沿用原结果",
  parse: "解析",
  extract_requirements: "要求提取",
  extract_materials: "材料提取",
  verify: "核验",
  supplement: "补材",
  add: "新增",
  replace: "替换",
  business_license: "营业执照",
  qualification_certificate: "资质证书",
  personnel_certificate: "人员证书",
  financial_report: "财务报告",
  performance_contract: "业绩合同",
  product_document: "产品资料",
  bank_credit_proof: "银行资信",
  tax_payment_proof: "纳税证明",
  social_security_proof: "社保证明",
  credit_query: "信用查询",
  performance_acceptance: "业绩验收",
  invoice: "发票",
  commitment: "承诺",
  commercial_response: "商务响应",
  performance_package: "业绩材料组",
  award_notice: "中标/成交公告",
  id_card: "身份证明",
  atomic: "独立材料",
  same_document: "同一文档",
  evidence_set: "同项目证据集",
  duplicate_views: "重复视图",
  contract: "合同",
  acceptance: "验收",
  announcement: "公告",
  certificate: "证书",
  query: "查询",
  other: "其他",
  native_text: "原生文字",
  ocr: "OCR文字",
  visual_observation: "模型视觉观察",
  manual_correction: "人工订正",
  pass: "满足",
  fail: "不满足",
  no_requirements: "暂无已发布要求",
  not_applicable: "不适用",
  not_verified: "未核验",
  verification: "核验结果",
};
export const label = (v: unknown) => words[String(v)] || String(v ?? "未提供");
export function Status({ value }: { value: unknown }) {
  const v = String(value);
  return (
    <Tag
      color={
        ["failed", "contradicted", "stale", "recheck_failed"].includes(v)
          ? "red"
          : ["needs_review", "unknown", "pending", "partial"].includes(v)
            ? "gold"
            : [
                  "active",
                  "succeeded",
                  "current",
                  "completed",
                  "confirmed",
                ].includes(v)
              ? "blue"
              : undefined
      }
    >
      {label(value)}
    </Tag>
  );
}
export function Details({
  value,
  title = "查看详细记录",
}: {
  value: unknown;
  title?: string;
}) {
  return (
    <details className="json-detail">
      <summary>{title}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}
export function Nothing({
  text = "暂无数据，请从上传与提取开始",
}: {
  text?: string;
}) {
  return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={text} />;
}
export function pageLabel(ref: Pick<Ref, "page_index" | "printed_page_label">) {
  const rawLabel = ref.printed_page_label;
  const label = rawLabel == null ? "" : String(rawLabel).trim().replace(/^P/i, "");
  const printed = label ? `P${label}` : "";
  const physical = ref.page_index != null ? `PDF ${ref.page_index}` : "";
  return [printed, physical].filter(Boolean).join(" · ") || "页码待回填";
}
export function References({
  refs,
  open,
  limit,
}: {
  refs?: Ref[];
  open: (ref: Ref) => void;
  limit?: number;
}) {
  const all = refs || [];
  const shown = limit ? all.slice(0, limit) : all;
  const button = (r: Ref, i: number) => (
    <Button
      key={`${r.block_id}-${i}`}
      size="small"
      onClick={() => open(r)}
      title={`${pageLabel(r)} · ${r.quote || r.block_id}`}
    >
      {pageLabel(r)} · 原文 {i + 1}
    </Button>
  );
  return (
    <Space wrap>
      {shown.map(button)}
      {limit != null && all.length > limit && (
        <details className="json-detail">
          <summary>另有 {all.length - limit} 处来源</summary>
          <Space wrap>
            {all.slice(limit).map((r, i) => button(r, i + limit))}
          </Space>
        </details>
      )}
    </Space>
  );
}
export interface WorkspaceData {
  project: Project;
  files: FileRecord[];
  requirements: Requirement[];
  extraction: Bag | null;
  checklist: ChecklistProjection | null;
  intake: Bag | null;
  materials: Material[];
  matrix: Matrix;
  activity: Activity;
  capabilities: Capabilities;
}
export interface Workspace extends WorkspaceData {
  refresh: () => Promise<void>;
  mutate: <T>(fn: () => Promise<T>) => Promise<T | undefined>;
  busy: boolean;
  notice?: React.ReactNode;
  source: (ref: Ref) => void;
  operation: (id?: string) => void;
}
export const WorkspaceContext = createContext<Workspace | null>(null);
export function useWorkspace() {
  const value = useContext(WorkspaceContext);
  if (!value) throw Error("工作区未加载");
  return value;
}
/** A mutation captures its exact payload and idempotency key. Only a network
 * failure offers explicit replay; 409 keeps the form and requires comparison.
 * No optimistic business-state updates or automatic repeated model execution.
 */
export function useMutation(refresh: () => Promise<void>) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState<Error>(),
    [replay, setReplay] = useState<() => Promise<unknown>>();
  async function mutate<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(undefined);
    setReplay(undefined);
    try {
      const result = await fn();
      await refresh();
      return result;
    } catch (e) {
      const err = e as Error;
      setError(err);
      if (
        err instanceof TypeError ||
        ["TimeoutError", "AbortError"].includes(err.name)
      )
        setReplay(() => fn);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  const notice = error && (
    <Alert
      type="error"
      showIcon
      message={
        error instanceof ApiError && error.status === 409
          ? "版本或操作发生冲突，未报告成功"
          : error.message
      }
      description={
        <>
          <p>
            {error instanceof ApiError
              ? `${error.code} · ${error.message} · ${error.requestId}`
              : "连接中断，服务器可能已接收。可用原幂等键重试本次操作。"}
          </p>
          {error instanceof ApiError && error.status === 409 && (
            <p>
              请刷新并对比当前版本，保留编辑内容；关闭并重新打开编辑以加载新版本，再提交新的操作意图。
            </p>
          )}
          {error instanceof ApiError && (
            <Details value={error.details} title="错误详情" />
          )}
          <Space>
            <Button onClick={() => void refresh()}>刷新当前数据</Button>
            {replay && (
              <Button disabled={busy} onClick={() => void mutate(replay)}>
                使用原请求重试
              </Button>
            )}
            <Button onClick={() => setError(undefined)}>关闭提示</Button>
          </Space>
        </>
      }
    />
  );
  return { busy, mutate, notice };
}
export function mutation<T>(path: string, body: unknown, method = "POST") {
  const key = intentKey();
  return () => write<T>(path, body, key, method);
}
