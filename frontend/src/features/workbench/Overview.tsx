/** 项目概览：把项目状态、要求确认、材料准备和核验进度整理成“下一步”。
 *
 * 只读 Workspace 数据，不触发写操作。步骤进度只统计已完成的 done 步骤，
 * 进行中不按半步计入；业务疑问先经 userNotes 过滤，不把开发诊断算作待澄清。
 */
import { Link } from "react-router-dom";
import { Button, Space } from "antd";
import { useWorkspace } from "./shared";
import {
  checkView,
  cleanText,
  formatDate,
  formatRelative,
  isActiveJob,
  jobKind,
  jobProgress,
  jobStatus,
  Status,
  userNotes,
} from "./presentation";

type StepState = "done" | "active" | "todo";

export default function Overview() {
  const w = useWorkspace();
  const project = w.project;
  const tenderFiles = w.files.filter((f) => f.source_kind === "tender" && f.active_state !== "superseded");
  const materialFiles = w.files.filter((f) => f.source_kind === "material");
  const currentMaterials = w.materials.filter((m) => m.artifact_state === "current");
  const materialsToCheck = currentMaterials.filter((m) => m.extraction_state !== "usable");
  const pending = w.requirements.filter((r) => r.review_state !== "confirmed").length;
  const confirmed = w.requirements.length - pending;
  const checklistItems = w.checklist?.items || [];
  // 同一句疑问可能被多个审查项共享；待办按“需要澄清的问题”计数，不按出现次数重复累加。
  const questionCount = new Set(checklistItems.flatMap((item) => userNotes(item.questions))).size;
  const checkItems = w.matrix.items || [];
  const checked = checkItems.filter((i) => i.result?.check_state).length;
  const checkTotal = checkItems.length || w.checklist?.summary.included_requirements || w.requirements.length;
  const failedFiles = w.files.filter((f) => f.parse_state === "failed" && f.active_state !== "superseded");
  const intakeActive = ["parsing", "waiting_extraction", "extracting"].includes(String(w.intake?.stage || ""));
  const intakeFailed =
    !!w.intake &&
    (["failed", "interrupted"].includes(String(w.intake.job_state)) || !!w.intake.advance_error);

  const unresolvedItems = checkItems.filter((item) => {
    const state = item.result?.check_state;
    return (
      ["missing", "contradicted", "needs_review", "partial"].includes(String(state)) ||
      (!state && ["awaiting_material", "awaiting_clarification", "ready_for_review"].includes(String(item.action_state))) ||
      item.validity === "stale"
    );
  });

  const tenderReady = w.requirements.length > 0 || tenderFiles.some((f) => f.parse_state === "succeeded");
  const stepTender: StepState = tenderReady ? "done" : intakeActive || intakeFailed ? "active" : "todo";
  const stepRequirements: StepState =
    w.requirements.length === 0 ? "todo" : pending === 0 ? "done" : "active";
  const stepMaterials: StepState =
    currentMaterials.length === 0 ? (materialFiles.length ? "active" : "todo") : materialsToCheck.length ? "active" : "done";
  const stepChecks: StepState =
    checked === 0 ? (confirmed > 0 && currentMaterials.length > 0 ? "active" : "todo") : unresolvedItems.length ? "active" : "done";

  const steps = [
    {
      key: "tender",
      to: "requirements",
      title: "上传招标文件",
      state: stepTender,
      note: tenderFiles.length
        ? `${tenderFiles[0].page_count ? `${tenderFiles[0].page_count} 页 · ` : ""}${w.requirements.length} 条要求`
        : "还没有上传招标文件",
    },
    {
      key: "requirements",
      to: "requirements",
      title: "确认招标要求",
      state: stepRequirements,
      note: w.requirements.length ? `已确认 ${confirmed} / ${w.requirements.length} 条` : "提取后逐条核对",
    },
    {
      key: "materials",
      to: "materials",
      title: "准备证明材料",
      state: stepMaterials,
      note: currentMaterials.length
        ? `${currentMaterials.length} 份当前材料 · ${materialsToCheck.length} 份待核对`
        : "还没有上传企业材料",
    },
    {
      key: "checks",
      to: "checks",
      title: "逐项核验",
      state: stepChecks,
      note: checked ? `已核验 ${checked} / ${checkTotal} 条已确认要求` : "确认要求并准备材料后开始",
    },
  ];
  // 进度只按“完成的步骤”计算，避免仅打开页面就显示一半完成、误导用户。
  const doneSteps = steps.filter((step) => step.state === "done").length;
  const percent = Math.round((doneSteps / steps.length) * 100);

  let next = {
    title: "先上传招标文件",
    description: "上传后系统会自动识别原文、提取资格与商务要求。",
    cta: "去上传",
    to: "materials",
  };
  if (intakeActive) {
    next = {
      title: "招标文件正在处理",
      description: "系统正在识别原文并提取要求，页面会自动更新，可以先去准备企业材料。",
      cta: "查看提取进度",
      to: "requirements",
    };
  } else if (intakeFailed) {
    next = {
      title: "招标文件处理中断了",
      description: "原件和已完成的部分都已保留。继续处理前，系统会让你确认当前内容。",
      cta: "查看并继续",
      to: "requirements",
    };
  } else if (w.requirements.length === 0) {
    next = {
      title: "还没有可用的招标要求",
      description: "可以先查看招标文件识别结果，确认后再提取要求。",
      cta: "查看招标文件",
      to: "materials",
    };
  } else if (pending > 0) {
    next = {
      title: `确认要核验的招标要求`,
      description: `还有 ${pending} 条要求没有确认。确认只表示你认可这条要求，不会改变之后的核验结论。`,
      cta: "逐条确认",
      to: "requirements",
    };
  } else if (currentMaterials.length === 0) {
    next = {
      title: "准备企业证明材料",
      description: "把营业执照、资质证书、业绩合同等材料上传进来，系统会识别关键信息。",
      cta: "上传材料",
      to: "materials",
    };
  } else if (checked === 0) {
    next = {
      title: "开始逐项核验",
      description: `已确认 ${confirmed} 条要求、${currentMaterials.length} 份当前材料，可以开始对照。`,
      cta: "开始核验",
      to: "checks",
    };
  } else if (unresolvedItems.length > 0) {
    next = {
      title: `处理 ${unresolvedItems.length} 条核验待办`,
      description: "缺少材料、材料不符或需要人工确认的条目，都单独列在核验结果里。",
      cta: "查看核验结果",
      to: "checks",
    };
  } else {
    next = {
      title: "当前范围内的核验已完成",
      description: "没有未处理的核验待办。仍建议在提交前做一次人工复核。",
      cta: "查看核验结果",
      to: "checks",
    };
  }

  const todos: Array<{ title: string; detail: string; to: string; tone: string }> = [];
  if (pending > 0)
    todos.push({
      title: `确认 ${pending} 条招标要求`,
      detail: "确认后才能把这些要求纳入核验。",
      to: "requirements",
      tone: "warning",
    });
  if (questionCount)
    todos.push({
      title: `澄清 ${questionCount} 处条款疑问`,
      detail: "部分条款存在表述冲突或信息不足，需要业务判断。",
      to: "requirements",
      tone: "info",
    });
  if (materialsToCheck.length)
    todos.push({
      title: `核对 ${materialsToCheck.length} 份材料信息`,
      detail: "识别结果需要人工确认后，才会作为可用证据。",
      to: "materials",
      tone: "warning",
    });
  if (checked === 0 && confirmed > 0 && currentMaterials.length > 0)
    todos.push({
      title: "开始逐项核验",
      detail: "已确认要求和材料都已准备好。",
      to: "checks",
      tone: "info",
    });
  if (unresolvedItems.length)
    todos.push({
      title: `处理 ${unresolvedItems.length} 条核验结果`,
      detail: "包括缺材料、材料不符和待人工确认的条目。",
      to: "checks",
      tone: "danger",
    });
  if (failedFiles.length)
    todos.push({
      title: `重新识别 ${failedFiles.length} 份文件`,
      detail: "文件识别失败不等于材料缺失，可以重试或换清晰版本。",
      to: "materials",
      tone: "warning",
    });

  const recentJobs = [...w.activity.jobs]
    .sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")))
    .slice(0, 4);

  return (
    <div className="overview">
      <section className="next-step-card">
        <div className="next-step-copy">
          <span className="eyebrow">建议下一步</span>
          <h2>{next.title}</h2>
          <p>{next.description}</p>
          <Link to={next.to} className="primary-link">
            {next.cta}
            <span aria-hidden="true"> →</span>
          </Link>
        </div>
        <div className="completion-ring" aria-label={`项目进度：已完成 ${doneSteps} / ${steps.length} 步`}>
          <svg viewBox="0 0 120 120">
            <circle cx="60" cy="60" r="52" className="ring-track" />
            <circle
              cx="60"
              cy="60"
              r="52"
              className="ring-value"
              strokeDasharray={`${(percent / 100) * 326.7} 326.7`}
            />
          </svg>
          <div className="ring-label">
            <strong>{percent}%</strong>
            <span>{doneSteps} / {steps.length} 步</span>
          </div>
        </div>
      </section>

      <div className="stat-grid">
        <StatCard label="招标要求" value={w.requirements.length} hint={w.checklist ? `${w.checklist.summary.checklist_items} 个审查项` : "条原始要求"} tone="blue" />
        <StatCard label="已确认" value={confirmed} hint={pending ? `还有 ${pending} 条待确认` : w.requirements.length ? "全部已确认" : "等待提取"} tone={confirmed ? "green" : ""} />
        <StatCard label="当前材料" value={currentMaterials.length} hint={materialsToCheck.length ? `${materialsToCheck.length} 份待核对` : "均已核对"} tone="purple" />
        <StatCard label="核验结果" value={checked} hint={checkItems.length ? `共 ${checkTotal} 条已确认要求` : "尚未开始核验"} tone={checked ? "orange" : ""} />
      </div>

      <section className="panel progress-panel">
        <div className="panel-head">
          <div>
            <h2>项目进度</h2>
            <p>按“读标 → 确认 → 备材 → 核验”四步推进。</p>
          </div>
          <span className="panel-meta">{doneSteps} / {steps.length} 步</span>
        </div>
        <div className="flow-track">
          {steps.map((step, index) => (
            <Link to={step.to} className={`flow-step ${step.state}`} key={step.key}>
              <span className="flow-dot">{step.state === "done" ? "✓" : index + 1}</span>
              <span className="flow-copy">
                <strong>{step.title}</strong>
                <span>{step.note}</span>
              </span>
            </Link>
          ))}
        </div>
      </section>

      <div className="overview-columns">
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>待办事项</h2>
              <p>按影响程度排序，先处理会影响判断的事项。</p>
            </div>
            <span className="count-pill">{todos.length}</span>
          </div>
          {todos.length ? (
            <div className="todo-list">
              {todos.slice(0, 5).map((todo) => (
                <Link to={todo.to} className="todo-row" key={todo.title}>
                  <span className={`todo-mark ${todo.tone}`} />
                  <span className="todo-copy">
                    <strong>{todo.title}</strong>
                    <span>{todo.detail}</span>
                  </span>
                  <span className="row-arrow" aria-hidden="true">→</span>
                </Link>
              ))}
            </div>
          ) : (
            <div className="all-clear">
              <span className="all-clear-mark">✓</span>
              <strong>当前没有待办</strong>
              <p>可以继续核对材料和核验结果，或检查是否有新版本的文件。</p>
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>最近处理</h2>
              <p>只显示最近的文件识别、提取和核验记录。</p>
            </div>
            <Link to="records" className="text-link">全部记录</Link>
          </div>
          {recentJobs.length ? (
            <div className="activity-list">
              {recentJobs.map((job) => {
                const source = w.files.find((file) => file.file_id === job.progress?.file_id)?.original_name;
                return (
                  <Link to="records" className="activity-row" key={job.job_id}>
                    <span className={`activity-mark ${isActiveJob(job) ? "active" : job.state === "failed" ? "failed" : "done"}`} />
                    <span className="activity-copy">
                      <strong>{jobKind(job.kind)}</strong>
                      <span>{source ? cleanText(source) : jobProgress(job)}</span>
                    </span>
                    <span className="activity-side">
                      <Status value={job.state} meta={jobStatus(job.state)} />
                      <span>{formatRelative(job.created_at)}</span>
                    </span>
                  </Link>
                );
              })}
            </div>
          ) : (
            <p className="muted panel-empty">还没有处理记录。上传招标文件后，这里会显示进度。</p>
          )}
        </section>
      </div>

      <div className="scope-note">
        <div>
          <strong>本次核验范围</strong>
          <span>{project.scope?.label || "供应商资格与商务要求"}</span>
        </div>
        <p>
          技术评审、程序性递交事项和最终投标决策不在自动判断范围。待编制响应和未来履约事项也不会被算作资格失败。
        </p>
      </div>
    </div>
  );
}

function StatCard({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: number;
  hint: string;
  tone?: string;
}) {
  return (
    <div className={`stat-card${tone ? ` tone-${tone}` : ""}`}>
      <span className="stat-label">{label}</span>
      <strong className="stat-value">{value}</strong>
      <span className="stat-hint">{hint}</span>
    </div>
  );
}
