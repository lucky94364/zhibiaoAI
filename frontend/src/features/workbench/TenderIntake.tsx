import { Alert, Button, Card, Checkbox, Progress, Space, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { get, intentKey, write } from "../../api/client";
import type { Bag, Capabilities } from "../../api/types";
import { mutation, useMutation, useWorkspace } from "./shared";

/** One chosen file creates a durable backend intake. Retrying a failed HTTP
 * request reuses this same body/key; reading or remounting never starts work. */
export function TenderStart({ refresh }: { refresh: () => Promise<void> }) {
  const navigate = useNavigate(), locked = useRef(false);
  const action = useMutation(refresh);
  const [canConvert, setCanConvert] = useState(false);
  const [selected, setSelected] = useState<File>();
  // This upload entry is also rendered on /projects, where no WorkspaceContext
  // exists. Fetch the converter capability directly instead of requiring it.
  useEffect(() => {
    const controller = new AbortController();
    get<Capabilities>("/capabilities", controller.signal)
      .then((value) => setCanConvert(value.word_converter === "available"))
      .catch(() => {
        // Keep the conservative "unavailable" message; upload still works.
      });
    return () => controller.abort();
  }, []);
  const [layout, setLayout] = useState<File>();
  const word = /^.*\.docx?$/i.test(selected?.name || "");
  async function upload(file: File, companion?: File) {
    if (locked.current) return;
    locked.current = true;
    const body = new FormData(); body.set("file", file);
    if (companion) body.set("layout_file", companion);
    const key = intentKey();
    try {
      await action.mutate(async () => {
        const result = await write<Bag>("/tender-intakes", body, key);
        navigate(`/projects/${result.project_id}/requirements`);
        return result;
      });
    } finally { locked.current = false; }
  }
  function choose(file?: File) {
    if (!file) return;
    setSelected(file); setLayout(undefined);
    // PDFs and images already carry their own page identity.  Word can use a
    // companion PDF, or the configured LibreOffice converter when available.
    if (!/\.docx?$/i.test(file.name)) { setSelected(undefined); void upload(file); }
  }
  return <Card className="tender-start">
    <Typography.Title level={2}>上传招标文件，直接提取要求</Typography.Title>
    <p>选择 PDF、Word 或图片，自动保存原件、解析并提取要求。无需先填写投标主体、负责人或截止时间。</p>
    <label className="upload-button">
      {action.busy ? "正在保存原件…" : selected ? "重新选择文件" : "选择招标文件并提取"}
      <input aria-label="选择招标文件并提取" type="file" accept=".pdf,.doc,.docx,.png,.jpg,.jpeg" disabled={action.busy}
        onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; choose(file); }} />
    </label>
    {word && <div className="section-gap">
      <p><strong>已选择 Word：{selected?.name}</strong></p>
      <p className="muted">Word 本身没有稳定物理页码。上传同一文档导出的 PDF 最稳；没有配套 PDF 时，系统会{ canConvert ? "尝试用 LibreOffice 自动转成冻结 PDF，再按页解析" : "保留 Word 原文，当前环境未检测到 LibreOffice，不能按页引用" }。自动转换的字体和分页仍可能与 Word 略有差异。</p>
      <label className="upload-button">
        {layout ? `已选择配套 PDF：${layout.name}` : "选择配套冻结 PDF（推荐，页码最稳）"}
        <input aria-label="选择配套冻结 PDF" type="file" accept=".pdf" disabled={action.busy}
          onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; setLayout(file); }} />
      </label>
      <Button type="primary" className="section-gap" loading={action.busy}
        onClick={() => selected && void upload(selected, layout)}>
        {layout ? "上传 Word 和配套 PDF 并提取" : canConvert ? "上传 Word 并自动转 PDF" : "仅按 Word 原文解析（无可靠页码）"}
      </Button>
    </div>}
    <p className="muted">后续核对材料时再补充必要信息；日期可选，不按系统当前时间限制上传或提取；配置后仍用于有效期等条款核对。</p>
    {action.notice}
  </Card>;
}
const stages: Record<string,string> = { parsing:"解析招标文件", waiting_extraction:"解析完成，等待提取", extracting:"提取招标要求", completed:"要求提取完成", stale:"结果已过期，请查看任务与来源" };
function duration(seconds: number) {
  return seconds >= 60 ? `${Math.floor(seconds / 60)}分${Math.round(seconds % 60)}秒` : `${Math.round(seconds)}秒`;
}
export default function TenderProgress() {
  const w = useWorkspace(); const r = w.intake;
  const [confirmed,setConfirmed] = useState(false);
  useEffect(() => setConfirmed(false), [w.project.input_revision, r?.advance_error?.code]);
  if (!r) return null;
  const p = r.progress || {}; const failed = ["failed","interrupted"].includes(r.job_state) || !!r.advance_error;
  const completed = r.stage === "completed";
  const elapsed = r.started_at ? Math.max(0, ((r.ended_at ? new Date(r.ended_at).valueOf() : Date.now()) - new Date(r.started_at).valueOf())/1000) : 0;
  const phase = completed ? "要求提取完成" : r.stage === "stale" ? stages.stale : r.job_state === "queued" ? "排队等待处理" : p.stage === "reconciling" ? "合并跨章节关系" : p.stage === "publishing" ? "保存要求清单" : stages[r.stage] || r.stage;
  return <Card className="section-gap" title={failed ? "处理暂停，请查看原因后恢复" : phase}>
    <Space wrap><span>原件已保存</span><span>本任务累计耗时 {duration(elapsed)}</span>
      {p.planned > 0 && <span>已完成 {p.completed || 0} / {p.planned} 批</span>}
      {!completed && !failed && r.job_state === "running" && p.in_flight > 0 && <span>{p.in_flight} 批模型处理中</span>}
    </Space>
    {p.planned > 0 && <Progress percent={completed ? 100 : Math.floor(100*(p.completed || 0)/p.planned)} status={failed ? "exception" : completed ? "success" : r.job_state === "running" ? "active" : "normal"} />}
    {p.stage === "extracting" && p.estimated_remaining_seconds != null && !completed && !failed && <p>预计还需约 {duration(p.estimated_remaining_seconds)}，根据已完成批次估算；模型响应与跨章节合并会影响实际耗时。</p>}
    {!completed && !failed && r.stage !== "stale" && <p>可离开或刷新，后台继续处理。此页面只读取进度，不会重复发起模型请求。</p>}
    {failed && <Alert type="error" message={r.error?.message || r.advance_error?.message || "任务已中断"} description="原件与已验证检查点保留。恢复会继续同一策略，不覆盖其他更新。" />}
    {completed && <Alert type="success" message="要求已列在下方，可直接查看原文、条件和疑问" description="处理完成不代表语义准确或完整覆盖，请同时查看提取范围与未解决来源。" />}
    {r.performance?.extraction_wall_seconds != null && <p>提取耗时 {duration(r.performance.extraction_wall_seconds)}；{r.performance.reconciliation_seconds != null ? `跨章节合并耗时 ${duration(r.performance.reconciliation_seconds)}` : "跨章节合并尚未结束"}。</p>}
    {failed && <Space direction="vertical">
      {r.advance_error && <><Alert type="warning" message="请先刷新并核对高级设置和文件版本，再确认按当前输入继续；不会静默使用新的输入。" />
        <Button onClick={() => {setConfirmed(false); void w.refresh();}}>刷新并核对当前输入</Button>
        <Checkbox checked={confirmed} onChange={e => setConfirmed(e.target.checked)}>已核对输入版本 {w.project.input_revision}，按此版本恢复提取</Checkbox></>}
      <Button loading={w.busy} disabled={!!r.advance_error && !confirmed} onClick={() => void w.mutate(mutation(`/projects/${w.project.project_id}/tender-intake/resume`, r.advance_error ? {expected_input_revision:w.project.input_revision} : {}))}>恢复此任务</Button>
    </Space>}
  </Card>;
}
