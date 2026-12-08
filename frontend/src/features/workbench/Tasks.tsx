import { useState } from "react";
import { Alert, Button, Drawer, Space, Table, Tag } from "antd";
import { get } from "../../api/client";
import type { Job, Operation } from "../../api/types";
import { mutation, useWorkspace } from "./shared";
import {
  cleanText,
  formatDateTime,
  formatRelative,
  friendlyError,
  jobKind,
  jobProgress,
  jobStatus,
  Status,
} from "./presentation";

const operationText: Record<string, string> = {
  supplement: "补充材料",
  replace: "替换材料",
  material_supplement: "补充材料",
  material_replace: "替换材料",
};

const JOB_ERROR_TEXT: Record<string, string> = {
  FILE_PARSE_FAILED: "文件没有成功识别，可以换一份清晰的文件再试。",
  FILE_PARSE_INCOMPLETE: "文件只识别了部分页面，结果还不完整。可以重试，或换一份更清晰、完整的文件。",
  FILE_UNSUPPORTED: "暂不支持这种文件格式，请上传 PDF、Word 或图片。",
  FILE_TOO_LARGE: "文件太大，暂时无法处理。可以压缩或拆分后再上传。",
  MATERIAL_EXTRACTION_INCOMPLETE:
    "材料没有全部识别完整：已识别的部分可能已作为待复核材料保留，未知或未处理部分只留历史。可以查看当前材料并重试剩余文件，或先检查文件是否清晰、页数是否完整。",
  MATERIAL_FOLDERS_PARTIAL:
    "部分文件夹没有识别完整，成功文件夹的材料已经发布。只需重试失败文件夹，不需要重跑已成功的部分。",
  MATERIAL_FOLDERS_FAILED:
    "这次涉及的文件夹都没有满足发布条件，没有替换当前材料。可以按文件夹分别重试，或先检查文件是否清晰、完整。",
  INPUT_NOT_READY: "这份文件的文字或图片还没准备好，暂时不能提取。请等识别完成后再试。",
  AI_OUTPUT_INVALID: "识别结果没有通过校验，这次没有采用。可以重试。",
  AI_UPSTREAM_FAILED: "识别服务暂时没有返回可用结果，请稍后重试。",
  AI_TIMEOUT: "识别服务响应超时，请稍后重试。",
  AI_NOT_CONFIGURED: "当前环境还没有配置可用的识别服务，请联系管理员。",
  AI_IMAGE_INPUT_UNAVAILABLE: "这份文件里的图片暂时无法读取，请检查图片是否清晰。",
  OCR_UNAVAILABLE: "图片文字识别暂时不可用，请稍后再试。",
  WORKER_INTERRUPTED: "处理被中断了，已经完成的部分会保留。可以重试。",
  JOB_HANDLER_UNAVAILABLE: "这项处理暂时不可用，请联系管理员。",
  SUPPLEMENT_STEP_FAILED: "这次材料变更没有全部完成，旧材料仍然有效。可以查看材料变更记录后重试。",
  STORAGE_UNAVAILABLE: "文件存储暂时不可用，请稍后重试。",
  STORAGE_MISSING: "找不到对应的原文件，请重新上传后再试。",
  STORAGE_CORRUPTED: "原文件读取失败，请重新上传后再试。",
  CONVERSION_FAILED: "文件转换没有完成，可以换一份 PDF 再试。",
  CONVERTER_UNAVAILABLE: "文件转换暂时不可用，请稍后重试。",
  PROVIDED_PDF_INVALID: "随附的 PDF 无法打开，请检查后重新上传。",
  PROVIDED_PDF_MISSING: "缺少随附的 PDF，请重新上传。",
  DATABASE_UNAVAILABLE: "系统暂时无法保存结果，请稍后重试。",
};

/** 活动索引只带失败文件夹的安全摘要；任务详情里才读取完整失败信息。 */
function failedFolders(job: Job): NonNullable<Job["failed_folders"]> {
  if (job.failed_folders?.length) return job.failed_folders;
  const outputFolders = job.output?.failed_folders;
  return Array.isArray(outputFolders)
    ? (outputFolders as NonNullable<Job["failed_folders"]>)
    : [];
}

/** 任务错误只给用户“发生了什么、能不能重试”，不直接透出模型或存储内部提示。 */
function jobErrorText(job: Job): string {
  return JOB_ERROR_TEXT[String(job.error?.code || "")] ||
    "这次处理没有完成。可以稍后重试，或检查对应文件是否清晰、完整。";
}

/** 处理记录面向项目成员，而不是运维：只说明做了什么、结果如何、
 * 是否需要重试；任务 ID、尝试次数、父任务和原始输出都不展示。 */
export default function Tasks() {
  const w = useWorkspace();
  const [detail, setDetail] = useState<Job>();
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");

  const jobs = w.activity.jobs;
  const fileMap = new Map(w.files.map((file) => [file.file_id, file]));
  /** 任务进度里的 file_id 只用来找回文件名；文件对用户有意义，任务字段本身不展示。 */
  const sourceName = (job: Job) => {
    const fileId = job.progress?.file_id;
    return fileId ? fileMap.get(String(fileId))?.original_name : undefined;
  };
  const active = jobs.filter((j) => ["queued", "running"].includes(j.state)).length;
  const done = jobs.filter((j) => j.state === "succeeded").length;
  const failed = jobs.filter((j) => ["failed", "interrupted"].includes(j.state)).length;
  const filtered = jobs.filter((j) => {
    if (filter === "active") return ["queued", "running"].includes(j.state);
    if (filter === "failed") return ["failed", "interrupted"].includes(j.state);
    if (filter === "done") return j.state === "succeeded";
    return true;
  });

  async function openDetail(job: Job) {
    setError("");
    setDetail(job);
    try {
      setDetail(await get<Job>(`/jobs/${job.job_id}`));
    } catch (e) {
      setError(friendlyError(e));
    }
  }

  const detailFolders = detail ? failedFolders(detail) : [];

  /** 服务端根据父任务里的失败文件夹选择文件；前端只提交文件夹序号和当前输入版本。 */
  async function retryFailedFolder(job: Job, folderIndex: number) {
    const accepted = await w.mutate(
      mutation(
        `/projects/${job.project_id}/material-extractions/${job.job_id}/folders/${folderIndex}/retry`,
        { expected_input_revision: w.project.input_revision },
      ),
    );
    if (accepted) {
      setDetail(undefined);
      setError("");
    }
  }

  return (
    <div className="records-page">
      <div className="page-head">
        <div>
          <span className="eyebrow">处理记录</span>
          <h1>系统做过什么，结果如何</h1>
          <p>查看文件识别、要求提取、材料识别和逐项核验的处理情况。失败的任务不会自动重试。</p>
        </div>
      </div>

      <div className="summary-strip">
        <SummaryPill value={active} label="正在处理" tone={active ? "info" : undefined} />
        <SummaryPill value={done} label="完成次数" />
        <SummaryPill value={failed} label="失败次数" tone={failed ? "danger" : undefined} />
        <SummaryPill value={jobs.length} label="记录条数" />
      </div>

      <div className="soft-note">
        <span className="soft-note-mark">i</span>
        <p>
          处理记录来自后端持久保存的任务，刷新页面后仍然保留。失败的识别不会把材料判成缺失；
          可以先检查文件是否完整，再手动重试。同一文件重试多次时，每次处理会各留一条记录。
        </p>
      </div>

      {w.activity.operations.length > 0 && (
        <section className="operation-section">
          <div className="section-head">
            <div>
              <h2>材料变更</h2>
              <p>补充或替换材料的操作会在这里留下记录。</p>
            </div>
          </div>
          <div className="operation-grid">
            {w.activity.operations.map((operation) => (
              <OperationCard key={operation.operation_id} operation={operation} open={() => w.operation(operation.operation_id)} />
            ))}
          </div>
        </section>
      )}

      <div className="filter-pills">
        {[
          ["all", `全部 ${jobs.length}`],
          ["active", `进行中 ${active}`],
          ["failed", `失败 ${failed} 次`],
          ["done", `完成 ${done} 次`],
        ].map(([key, text]) => (
          <button key={key} className={filter === key ? "active" : ""} onClick={() => setFilter(key)}>
            {text}
          </button>
        ))}
      </div>

      <Table
        rowKey="job_id"
        className="record-table"
        dataSource={filtered}
        pagination={{ pageSize: 12, showSizeChanger: false }}
        scroll={{ x: 820 }}
        columns={[
          {
            title: "处理内容",
            width: 300,
            render: (_: unknown, j: Job) => (
              <div className="record-name">
                <strong>{jobKind(j.kind)}</strong>
                <span>{sourceName(j) ? cleanText(sourceName(j)) : jobProgress(j)}</span>
                {j.parent_job_id && <span className="muted">由上一项处理自动继续</span>}
              </div>
            ),
          },
          {
            title: "状态",
            width: 150,
            render: (_: unknown, j: Job) => (
              <div className="status-stack">
                <Status value={j.state} meta={jobStatus(j.state)} />
              </div>
            ),
          },
          {
            title: "时间",
            width: 150,
            render: (_: unknown, j: Job) =>
              j.created_at ? (
                <span title={formatDateTime(j.created_at)}>{formatRelative(j.created_at)}</span>
              ) : (
                <span className="muted">—</span>
              ),
          },
          {
            title: "操作",
            width: 220,
            render: (_: unknown, j: Job) => {
              const owned = j.kind !== "supplement" && !!j.owner_operation_id;
              const folderFailures = failedFolders(j);
              return (
                <Space size={4} wrap>
                  <Button size="small" onClick={() => void openDetail(j)}>详情</Button>
                  {["failed", "interrupted"].includes(j.state) &&
                    (j.kind === "supplement" ? (
                      <Button
                        size="small"
                        type="link"
                        onClick={() =>
                          w.operation(
                            j.owner_operation_id ||
                              w.activity.operations.find((o) => o.job_id === j.job_id)?.operation_id,
                          )
                        }
                      >
                        查看材料变更
                      </Button>
                    ) : folderFailures.length > 0 ? (
                      <Button size="small" type="link" onClick={() => void openDetail(j)}>
                        按文件夹重试
                      </Button>
                    ) : (
                      <Button
                        size="small"
                        type="link"
                        disabled={w.busy || owned}
                        onClick={() => void w.mutate(mutation(`/jobs/${j.job_id}/retry`, {}))}
                      >
                        {owned ? "随材料变更恢复" : "重试"}
                      </Button>
                    ))}
                </Space>
              );
            },
          },
        ]}
        locale={{ emptyText: "这个筛选下没有处理记录" }}
      />

      <p className="page-footnote">
        识别失败、等待补充材料和待人工确认是不同情况，不会互相替代。
      </p>

      <Drawer
        width={600}
        open={!!detail}
        onClose={() => setDetail(undefined)}
        title="处理详情"
      >
        {detail && (
          <div className="detail-content">
            <h2>{jobKind(detail.kind)}</h2>
            <div className="mini-tags">
              <Status value={detail.state} meta={jobStatus(detail.state)} />
              {detail.created_at && <Tag bordered={false} className="mini-tag">{formatDateTime(detail.created_at)}</Tag>}
            </div>
            {!detail.error && (
              <p className="detail-lead">
                {sourceName(detail) ? `${cleanText(sourceName(detail))} · ${jobProgress(detail)}` : jobProgress(detail)}
              </p>
            )}
            {detailFolders.length > 0 ? (
              <Alert
                type="warning"
                showIcon
                message="有文件夹没有完成"
                description={
                  `${detailFolders.length} 个文件夹失败；可以只重试失败文件夹，不需要重跑整批。已成功的部分会保留。`
                }
              />
            ) : detail.error ? (
              <Alert
                type="error"
                showIcon
                message="这次处理没有完成"
                description={jobErrorText(detail)}
              />
            ) : ["queued", "running"].includes(detail.state) ? (
              <Alert
                type="info"
                showIcon
                message="还在处理"
                description="可以离开这个页面；处理会继续，回来后刷新即可看到结果。"
              />
            ) : (
              <Alert type="success" showIcon message="这次处理已经完成" />
            )}
            <div className="detail-section">
              <h3>处理说明</h3>
              <p>{jobExplanation(detail.kind)}</p>
            </div>
            {detailFolders.length > 0 && (
              <div className="detail-section">
                <h3>失败文件夹</h3>
                <p className="muted">
                  按上传目录分别重试。只重试失败文件夹，已成功的部分不会重复提取。
                </p>
                {detailFolders.map((folder, index) => (
                  <div className="suggestion-item" key={`${folder.folder || folder.label || "root"}-${index}`}>
                    <div>
                      <strong>{folder.label || folder.folder || "根目录文件"}</strong>
                      <p>
                        {folder.code
                          ? JOB_ERROR_TEXT[folder.code] || folder.message || "这个文件夹没有完成识别。"
                          : folder.message || "这个文件夹没有完成识别。"}
                      </p>
                      <span className="muted">{folder.file_count || 0} 个文件</span>
                    </div>
                    <Button
                      size="small"
                      type="primary"
                      loading={w.busy}
                      onClick={() => void retryFailedFolder(detail, index)}
                    >
                      重试这个文件夹
                    </Button>
                  </div>
                ))}
              </div>
            )}
            {error && <p className="form-error">{error}</p>}
            <div className="drawer-actions">
              <Button onClick={() => setDetail(undefined)}>关闭</Button>
              {detailFolders.length === 0 && ["failed", "interrupted"].includes(detail.state) && detail.kind !== "supplement" && !detail.owner_operation_id && (
                <Button
                  type="primary"
                  loading={w.busy}
                  onClick={async () => {
                    if (await w.mutate(mutation(`/jobs/${detail.job_id}/retry`, {}))) setDetail(undefined);
                  }}
                >
                  重试这次处理
                </Button>
              )}
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

function OperationCard({ operation, open }: { operation: Operation; open: () => void }) {
  return (
    <div className="operation-card">
      <div>
        <strong>{operationText[operation.operation] || "材料变更"}</strong>
        <Status value={operation.state} />
      </div>
      <p>
        {operation.affected_requirement_ids.length
          ? `会影响 ${operation.affected_requirement_ids.length} 条要求，处理完后需要重新核验。`
          : "正在处理上传或替换的材料。"}
      </p>
      <Button size="small" onClick={open}>查看记录</Button>
    </div>
  );
}

function SummaryPill({ value, label: text, tone }: { value: number; label: string; tone?: string }) {
  return (
    <div className={`summary-pill${tone ? ` is-${tone}` : ""}`}>
      <strong>{value}</strong>
      <span>{text}</span>
    </div>
  );
}

function jobExplanation(kind: string) {
  if (kind === "parse") return "读取文件中的文字和页面，供后续提取要求或材料使用。";
  if (kind === "extract_requirements") return "从招标文件中整理出资格、商务和交付条款。";
  if (kind === "extract_materials") return "从材料原件中识别企业、证书、合同等信息，并保留原文页码。";
  if (kind === "verify") return "把已确认的要求和当前材料逐项对照，给出支持、缺少或待确认的线索。";
  if (kind === "supplement") return "补充或替换材料，并按影响范围重新核验。";
  return "系统后台处理任务。";
}
