import { Alert, Button, Checkbox, Progress, Space } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { get, intentKey, write } from "../../api/client";
import type { Bag, Capabilities } from "../../api/types";
import { mutation, useMutation, useWorkspace } from "./shared";
import { Status, userText } from "./presentation";

const ACCEPT = ".pdf,.doc,.docx,.png,.jpg,.jpeg";

/** 上传招标文件后由后端创建持久处理任务；失败重试复用同一幂等键。
 * 上传入口只负责“开始”，不在浏览器推断要求或核验结果。
 */
export function TenderStart({ refresh }: { refresh: () => Promise<void> }) {
  const navigate = useNavigate();
  const action = useMutation(refresh);
  const [canConvert, setCanConvert] = useState(false);
  const [selected, setSelected] = useState<File>();
  const [layout, setLayout] = useState<File>();
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState("");
  const locked = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    get<Capabilities>("/capabilities", controller.signal)
      .then((value) => setCanConvert(value.word_converter === "available"))
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  const word = /\.docx?$/i.test(selected?.name || "");

  async function upload(file: File, companion?: File) {
    if (locked.current) return;
    locked.current = true;
    setLocalError("");
    const body = new FormData();
    body.set("file", file);
    if (companion) body.set("layout_file", companion);
    const key = intentKey();
    try {
      await action.mutate(async () => {
        const result = await write<Bag>("/tender-intakes", body, key);
        navigate(`/projects/${result.project_id}/overview`);
        return result;
      });
    } finally {
      locked.current = false;
    }
  }

  function choose(file?: File) {
    if (!file) return;
    if (!new RegExp(`(${ACCEPT.replace(/\./g, "\\.").replace(/,/g, "|")})$`, "i").test(file.name)) {
      setLocalError("暂不支持这种文件，请选择 PDF、Word 或图片。");
      return;
    }
    setLocalError("");
    setSelected(file);
    setLayout(undefined);
    // PDF/图片自带页码，选中后直接开始；Word 先让用户确认是否带配套 PDF。
    if (!/\.docx?$/i.test(file.name)) {
      setSelected(undefined);
      void upload(file);
    }
  }

  return (
    <section className={`intake-card${dragging ? " is-dragging" : ""}`}>
      <div className="intake-head">
        <div>
          <span className="eyebrow light">开始一个新项目</span>
          <h2>上传招标文件</h2>
          <p>自动识别原文、提取资格与商务要求；能定位的原文会保留页码，定位不到时会明确标注。</p>
        </div>
        <span className="intake-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
            <path d="M7 3.5h7l4 4V20a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
            <path d="M14 3.5V8h4M9 12h6M9 16h6" />
          </svg>
        </span>
      </div>

      {!word ? (
        <label
          className="intake-drop"
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            choose(e.dataTransfer.files?.[0]);
          }}
        >
          <input
            type="file"
            accept={ACCEPT}
            disabled={action.busy}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              choose(file);
            }}
          />
          <span className="drop-arrow" aria-hidden="true">↑</span>
          <strong>{action.busy ? "正在保存招标文件…" : "选择或拖入招标文件"}</strong>
          <span>支持 PDF、Word、JPG、PNG</span>
        </label>
      ) : (
        <div className="intake-word">
          <div className="selected-file">
            <span className="file-badge">DOC</span>
            <div>
              <strong>{selected?.name}</strong>
              <span>已选择 Word 文件</span>
            </div>
            <Button type="text" size="small" onClick={() => setSelected(undefined)} disabled={action.busy}>
              更换
            </Button>
          </div>
          <p className="intake-hint">
            推荐同时上传由这份 Word 导出的 PDF，页码会更稳定。
            {canConvert ? "如果没有 PDF，也可以自动转换后再识别。" : "当前环境没有自动转换能力，只能按 Word 原文识别。"}
          </p>
          <label className="intake-subdrop">
            <input
              type="file"
              accept=".pdf"
              disabled={action.busy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                setLayout(file);
              }}
            />
            {layout ? `已选择配套 PDF：${layout.name}` : "选择配套 PDF（推荐）"}
          </label>
          <Button
            type="primary"
            block
            size="large"
            loading={action.busy}
            onClick={() => selected && void upload(selected, layout)}
          >
            {layout ? "上传并开始提取" : canConvert ? "上传 Word 并自动转换" : "按 Word 原文开始提取"}
          </Button>
        </div>
      )}

      <div className="intake-foot">
        <span className="secure-dot" />
        原件保存在本项目，识别和处理都在系统后台完成
      </div>
      {localError && <Alert className="section-gap" type="error" showIcon message={localError} />}
      {action.notice}
    </section>
  );
}

const stageText: Record<string, string> = {
  parsing: "正在识别招标文件",
  waiting_extraction: "文件已识别，准备提取要求",
  extracting: "正在提取招标要求",
  completed: "招标要求已提取",
  stale: "招标要求基于较早版本",
};

function duration(seconds: number) {
  if (seconds >= 60) return `${Math.floor(seconds / 60)} 分 ${Math.round(seconds % 60)} 秒`;
  return `${Math.round(seconds)} 秒`;
}

/** 招标提取进度卡片：只显示用户可理解的阶段、完成比例和可执行的恢复动作。 */
export default function TenderProgress() {
  const w = useWorkspace();
  const r = w.intake;
  const [confirmed, setConfirmed] = useState(false);
  useEffect(() => setConfirmed(false), [w.project.input_revision, r?.advance_error?.code]);
  if (!r) return null;

  const p = r.progress || {};
  const failed = ["failed", "interrupted"].includes(r.job_state) || !!r.advance_error;
  const completed = r.stage === "completed";
  const stale = r.stage === "stale";
  const percent = p.planned > 0 ? Math.min(100, Math.floor((100 * (p.completed || 0)) / p.planned)) : undefined;
  const title = failed
    ? "招标文件处理没有完成"
    : stale
      ? "招标要求基于较早版本"
      : stageText[String(r.stage)] || "正在处理招标文件";

  if (completed && !failed && !stale) {
    return (
      <div className="intake-done">
        <span className="intake-done-mark">✓</span>
        <div>
          <strong>招标文件已识别，要求已整理</strong>
          <p>
            已提取 {w.requirements.length} 条要求。提取完成不代表每条都准确，请继续核对清单和原文。
          </p>
        </div>
        <Status value="succeeded" meta={{ label: "已完成", tone: "success" }} />
      </div>
    );
  }

  return (
    <section className={`intake-progress${failed || stale ? " is-warning" : ""}`}>
      <div className="intake-progress-head">
        <div>
          <span className="eyebrow">招标文件处理</span>
          <h3>{title}</h3>
          <p>
            {failed
              ? "原件和已经完成的结果都已保留，不会因为这次中断而丢失。"
              : stale
                ? "原文件和现有清单都保留。旧结果不会被当作当前结论，确认前请对照最新原件。"
                : "可以离开或刷新页面，后台会继续处理。"}
            {!failed && !stale && r.started_at && (
              <span className="muted"> 已用时约 {duration(Math.max(0, ((r.ended_at ? new Date(r.ended_at).valueOf() : Date.now()) - new Date(r.started_at).valueOf()) / 1000))}。</span>
            )}
          </p>
        </div>
        <Status value={failed ? "failed" : stale ? "stale" : "running"} />
      </div>

      {!failed && !stale && (
        <>
          <Progress percent={percent} showInfo={percent != null} status="active" strokeColor="#245ee8" />
          <p className="muted">
            {p.planned > 0 ? `已完成 ${p.completed || 0} / ${p.planned} 组原文。` : "正在准备原文分组。"}
            系统会先识别页面，再合并跨章节的重复要求。
          </p>
        </>
      )}

      {failed && (
        <div className="intake-failure">
          <Alert
            type="error"
            showIcon
            message={r.advance_error?.message ? "需要确认后才能继续" : "这次处理中断了"}
            description={cleanError(r.error?.message || r.advance_error?.message)}
          />
          {r.advance_error && (
            <label className="confirm-line">
              <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
                我已核对当前项目内容，确认按当前版本继续
              </Checkbox>
            </label>
          )}
          <Space wrap>
            <Button onClick={() => void w.refresh()}>刷新查看</Button>
            <Button
              type="primary"
              loading={w.busy}
              disabled={!!r.advance_error && !confirmed}
              onClick={() =>
                void w.mutate(
                  mutation(
                    `/projects/${w.project.project_id}/tender-intake/resume`,
                    r.advance_error ? { expected_input_revision: w.project.input_revision } : {},
                  ),
                )
              }
            >
              继续处理
            </Button>
          </Space>
        </div>
      )}

    </section>
  );
}

function cleanError(message?: string): string {
  const text = userText(message);
  return text || "处理过程中遇到问题，请稍后重试；如果多次失败，请换一份清晰的文件。";
}
