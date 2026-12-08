import { useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Input,
  Modal,
  Space,
  Tag,
} from "antd";
import { Link } from "react-router-dom";
import type { Bag, Material, Ref, Requirement } from "../../api/types";
import { mutation, References, useWorkspace } from "./shared";
import {
  actionReasonText,
  actionStatus,
  checkStatus,
  checkView,
  cleanText,
  conditionReason,
  label,
  materialType,
  reviewStatus,
  Status,
  validityStatus,
  type Meta,
} from "./presentation";

const conditionMeta: Record<string, Meta> = {
  pass: { label: "条件满足", tone: "success" },
  fail: { label: "条件不满足", tone: "danger" },
  unknown: { label: "条件待确认", tone: "warning" },
};

/** 后端 candidate_material_ids 可能保留全目录供复核；真正可引用的数量看 coverage.candidate_count。 */
function candidateCounts(result: Bag | undefined, candidates: Material[]) {
  const coverage = result?.provenance?.coverage as Bag | undefined;
  const candidate = coverage?.candidate_count;
  const catalog = coverage?.catalog_count;
  return {
    candidateCount: candidate == null ? candidates.length : Number(candidate) || 0,
    catalogCount: catalog == null ? candidates.length : Number(catalog) || 0,
  };
}

export default function Checks() {
  const w = useWorkspace();
  const [item, setItem] = useState<Bag>();
  const [review, setReview] = useState<Bag>();
  const [note, setNote] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [reviewRevision, setReviewRevision] = useState(w.project.input_revision);
  const [startOpen, setStartOpen] = useState(false);
  const [filter, setFilter] = useState("all");

  const matrix = w.matrix;
  const checklist = w.checklist;
  const technicalIds = new Set(
    (checklist?.excluded || []).filter((row) => row.reason === "technical").map((row) => row.requirement_id),
  );
  const scopeIds = new Set((checklist?.items || []).flatMap((row) => row.requirement_ids));
  const confirmedIds = w.requirements
    .filter(
      (r) =>
        r.review_state === "confirmed" &&
        !technicalIds.has(r.requirement_id) &&
        (scopeIds.size === 0 || scopeIds.has(r.requirement_id)),
    )
    .map((r) => r.requirement_id);
  // 材料审查项和底层要求不是同一单位：一个审查项可能关联多条原文要求，
  // 多条审查项也可能共享同一条要求。confirmedIds 是实际提交核验的去重
  // 资格/商务要求；空状态同时说明审查项数、底层要求数和排除的技术项数。
  const confirmedSet = new Set(confirmedIds);
  const confirmedMaterialItems = (w.board?.material_items || []).filter(
    (item) => item.review_state === "confirmed" && item.requirement_ids.some((id) => confirmedSet.has(id)),
  ).length;
  const confirmedTechnical = w.requirements.filter(
    (r) => r.review_state === "confirmed" && technicalIds.has(r.requirement_id),
  ).length;
  const confirmedUnderlying = w.requirements.filter(
    (r) => r.review_state === "confirmed" && (confirmedSet.has(r.requirement_id) || technicalIds.has(r.requirement_id)),
  ).length;
  const confirmedSummary = confirmedMaterialItems > 0
    ? `已确认 ${confirmedMaterialItems} 个材料审查项，共关联 ${confirmedUnderlying} 条底层要求；本次核验 ${confirmedIds.length} 条资格/商务要求${confirmedTechnical ? `（技术评审 ${confirmedTechnical} 条不纳入）` : ""}`
    : `已确认 ${confirmedIds.length} 条要求`;

  const stageByRequirement = new Map<string, "qualification" | "commercial">();
  (checklist?.items || []).forEach((row) => {
    row.requirement_ids.forEach((id) => stageByRequirement.set(id, row.stage));
  });
  const requirementMap = new Map(w.requirements.map((r) => [r.requirement_id, r]));
  const materialMap = new Map(w.materials.map((m) => [m.material_id, m]));

  const counts = {
    all: matrix.items.length,
    supported: 0,
    partial: 0,
    missing: 0,
    contradicted: 0,
    needs_review: 0,
    not_verified: 0,
    action: 0,
  };
  matrix.items.forEach((row) => {
    const state = row.result?.check_state;
    if (state && state in counts) counts[state as keyof typeof counts]++;
    else if (!state) counts.action++;
    else counts.not_verified++;
  });
  const filteredItems = matrix.items.filter((row) => {
    const state = row.result?.check_state;
    if (filter === "all") return true;
    if (filter === "review") return ["needs_review", "partial"].includes(String(state));
    if (filter === "pending") {
      return !row.result || !["supported", "missing", "contradicted", "needs_review", "partial"].includes(String(state));
    }
    return state === filter;
  });
  const unresolved = matrix.items.filter((row) => {
    const state = row.result?.check_state;
    return (
      ["missing", "contradicted", "needs_review", "partial"].includes(String(state)) ||
      (!state && ["awaiting_material", "awaiting_clarification", "ready_for_review"].includes(String(row.action_state))) ||
      row.validity === "stale"
    );
  }).length;

  function beginReview(row: Bag) {
    setReview(row);
    setReviewRevision(w.project.input_revision);
    setNote("");
    setReviewError("");
  }

  async function submitReview(decision: "confirm" | "request_changes") {
    if (!review?.result?.check_id) return;
    if (decision === "request_changes" && !note.trim()) {
      setReviewError("请说明需要修改或继续核对的地方。");
      return;
    }
    const result = await w.mutate(
      mutation(`/projects/${w.project.project_id}/reviews`, {
        target_kind: "check",
        target_id: review.result.check_id,
        target_revision: null,
        expected_input_revision: reviewRevision,
        decision,
        note: note.trim(),
      }),
    );
    if (result) setReview(undefined);
  }

  async function startVerification() {
    if (!confirmedIds.length) return;
    const result = await w.mutate(
      mutation(`/projects/${w.project.project_id}/verifications`, {
        requirement_ids: confirmedIds,
        expected_input_revision: w.project.input_revision,
      }),
    );
    if (result) setStartOpen(false);
  }

  if (!matrix.items.length) {
    return (
      <div className="checks-page">
        <div className="page-head">
          <div>
            <span className="eyebrow">核验结果</span>
            <h1>逐项对照要求与材料</h1>
            <p>每条结果都会分开显示：材料是否支持、结果是否仍然有效、人工是否已经复核。</p>
          </div>
          <Button onClick={() => w.operation()}>补充 / 替换材料</Button>
        </div>
        <div className="empty-panel">
          <div className="empty-illustration" aria-hidden="true">◎</div>
          <h3>{confirmedIds.length ? "可以开始核验了" : "还没有可核验的要求"}</h3>
          <p>
            {confirmedIds.length
              ? `${confirmedSummary}，并且已经准备了 ${w.materials.filter((m) => m.artifact_state === "current").length} 份当前材料。`
              : "先到“招标要求”中确认要核验的资格或商务条款，确认后才能开始。"}
          </p>
          {confirmedIds.length ? (
            <Button type="primary" size="large" onClick={() => setStartOpen(true)}>
              开始核验 {confirmedIds.length} 条要求
            </Button>
          ) : (
            <Link to={`/projects/${w.project.project_id}/requirements`} className="primary-link">
              去确认招标要求 →
            </Link>
          )}
        </div>
        <StartModal
          open={startOpen}
          count={confirmedIds.length}
          existing={false}
          busy={w.busy}
          close={() => setStartOpen(false)}
          start={() => void startVerification()}
        />
      </div>
    );
  }

  return (
    <div className="checks-page">
      <div className="page-head">
        <div>
          <span className="eyebrow">核验结果</span>
          <h1>逐项对照要求与材料</h1>
          <p>
            共 {matrix.items.length} 条要求。业务结论、有效性和人工复核分开呈现，
            待编制响应和未来履约不会被算作资格失败。
          </p>
        </div>
        <Space wrap>
          <Button onClick={() => w.operation()} disabled={w.busy}>补充 / 替换材料</Button>
          <Button
            type="primary"
            disabled={!confirmedIds.length || w.busy}
            onClick={() => setStartOpen(true)}
          >
            重新核验
          </Button>
        </Space>
      </div>

      {!confirmedIds.length && (
        <div className="soft-note is-warning">
          <span className="soft-note-mark">!</span>
          <p>
            当前没有已确认的资格/商务要求，暂时不能重新核验。可以先到
            <Link to={`/projects/${w.project.project_id}/requirements`}> 招标要求 </Link>
            中确认条款；已有核验结果仍会保留。
          </p>
        </div>
      )}

      {matrix.has_stale && (
        <Alert
          className="section-gap"
          type="warning"
          showIcon
          message="有结果已经过期"
          description="项目内容发生变化后，旧结果不再作为当前结论。请重新核验受影响的条目。"
        />
      )}
      {matrix.is_simulated && (
        <Alert
          className="section-gap"
          type="warning"
          showIcon
          message="这批结果是模拟 AI 生成的"
          description="只用于演示页面和流程，不能作为真实投标判断。"
        />
      )}

      <div className="check-summary-grid">
        <SummaryCard label="材料支持" value={counts.supported} hint="现有材料可以支持" tone={counts.supported ? "success" : "neutral"} onClick={() => setFilter("supported")} active={filter === "supported"} />
        <SummaryCard label="缺少材料" value={counts.missing} hint="还没有找到可用证明" tone={counts.missing ? "danger" : "neutral"} onClick={() => setFilter("missing")} active={filter === "missing"} />
        <SummaryCard label="需要人工复核" value={counts.needs_review + counts.partial} hint="逐条看依据或补充材料" tone={counts.needs_review + counts.partial ? "warning" : "neutral"} onClick={() => setFilter("review")} active={filter === "review"} />
        <SummaryCard label="尚未核验" value={counts.action + counts.not_verified} hint="待办或没有形成结论" tone="neutral" onClick={() => setFilter("pending")} active={filter === "pending"} />
      </div>

      <div className="filter-pills">
        {([
          ["all", `全部 ${counts.all}`],
          counts.supported > 0 && ["supported", `支持 ${counts.supported}`],
          counts.missing > 0 && ["missing", `缺少 ${counts.missing}`],
          counts.contradicted > 0 && ["contradicted", `不符 ${counts.contradicted}`],
          counts.needs_review + counts.partial > 0 && [
            "review",
            `需人工复核 ${counts.needs_review + counts.partial}`,
          ],
          counts.action + counts.not_verified > 0 && [
            "pending",
            `待核验 ${counts.action + counts.not_verified}`,
          ],
        ].filter(Boolean) as [string, string][]).map(([key, text]) => (
          <button
            key={key}
            className={filter === key ? "active" : ""}
            onClick={() => setFilter(key)}
          >
            {text}
          </button>
        ))}
        {unresolved > 0 && <span className="filter-alert">{unresolved} 条需要继续处理</span>}
      </div>

      <div className="check-list">
        {filteredItems.map((row) => {
          const requirement = requirementMap.get(row.requirement_id);
          const view = checkView(row);
          const stage = stageByRequirement.get(row.requirement_id);
          const candidates: Material[] = ((row.result?.candidate_material_ids || []) as string[])
            .map((id) => materialMap.get(id))
            .filter((m: Material | undefined): m is Material => !!m);
          const { candidateCount, catalogCount } = candidateCounts(row.result, candidates);
          const explanation =
            row.result?.check_state === "needs_review" && candidateCount === 0
              ? catalogCount > 0
                ? "目录里的材料还没有经过人工确认，暂时不能作为这条要求的证明。"
                : "还没有上传可以核对的材料。"
              : view.explanation;
          const actionReason = actionReasonText(row.action_reason || row.stale_reason || row.reuse_reason);
          return (
            <article className={`check-card${view.isActionOnly ? " is-action" : ""}`} key={row.requirement_id}>
              <div className="check-card-main">
                <div className="check-card-title">
                  <h3>{cleanText(requirement?.title) || "未命名要求"}</h3>
                  <div className="mini-tags">
                    {stage && <Tag bordered={false} className="mini-tag">{stage === "qualification" ? "资格性审查" : "商务审查"}</Tag>}
                    {!stage && requirement && <Tag bordered={false} className="mini-tag">{label(requirement.category)}</Tag>}
                    <Status value={row.validity} meta={validityStatus(row.validity)} />
                    {row.result && <Status value={row.result.check_state} meta={checkStatus(row.result.check_state)} />}
                  </div>
                </div>
                <p className="check-explain">{explanation}</p>

                {candidates.length > 0 && candidateCount > 0 && (
                  <div className="candidate-line">
                    <b>相关材料</b>
                    <span>
                      {candidates.slice(0, 3).map((m) => cleanText(m.title)).join("、")}
                      {candidateCount > 3 ? ` 等 ${candidateCount} 份` : ""}
                    </span>
                  </div>
                )}
                {row.result && candidateCount === 0 && (
                  <div className="candidate-line muted">
                    <b>材料情况</b>
                    <span>
                      {row.result.check_state === "missing"
                        ? "还没有找到可用的证明材料"
                        : catalogCount > 0
                          ? `目录中的 ${catalogCount} 份材料目前都不能直接作为这条要求的证明，需要人工核对。`
                          : "还没有上传可核对的材料。"}
                    </span>
                  </div>
                )}

                <div className="check-card-foot">
                  <div className="status-line">
                    <Status value={row.action_state} meta={actionStatus(row.action_state)} />
                    {actionReason && <span className="action-reason">{actionReason}</span>}
                    {row.result && (
                      <span className={`review-inline${row.review_state === "confirmed" ? " done" : ""}`}>
                        {row.review_state === "confirmed" ? "人工复核：已完成" : "人工复核：未完成"}
                      </span>
                    )}
                  </div>
                  <div className="row-actions">
                    <Button size="small" onClick={() => setItem(row)}>查看依据</Button>
                    {row.result && row.validity === "current" && (
                      <Button size="small" type="link" disabled={w.busy} onClick={() => beginReview(row)}>
                        记录复核
                      </Button>
                    )}
                  </div>
                </div>
              </div>
            </article>
          );
        })}
        {!filteredItems.length && (
          <div className="empty-panel compact">
            <h3>这个筛选下没有结果</h3>
            <p>可以切换到“全部”查看其他核验条目。</p>
            <Button onClick={() => setFilter("all")}>查看全部</Button>
          </div>
        )}
      </div>

      <Drawer
        width={720}
        open={!!item}
        onClose={() => setItem(undefined)}
        title="核验依据"
        className="detail-drawer"
      >
        {item && <CheckDetail item={item} close={() => setItem(undefined)} openReview={() => beginReview(item)} />}
      </Drawer>

      <Modal
        title="记录人工复核"
        open={!!review}
        onCancel={() => setReview(undefined)}
        footer={null}
        width={580}
        destroyOnHidden
      >
        {review && (
          <div className="review-modal">
            <h3>
              {cleanText(requirementMap.get(review.requirement_id)?.title) || "核验条目"}
            </h3>
            <div className="mini-tags">
              <Status value={review.result?.check_state} meta={checkStatus(review.result?.check_state)} />
              <Status value={review.validity} meta={validityStatus(review.validity)} />
            </div>
            <p className="review-help">
              复核只记录你的人工意见，不会改变系统给出的业务结论。缺材料或待确认仍然会保留。
            </p>
            <label className="field-label" htmlFor="check-review-note">复核意见</label>
            <Input.TextArea
              id="check-review-note"
              rows={4}
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
                setReviewError("");
              }}
              placeholder="例如：已核对原件，证书在有效期内；或需要补充某项说明。"
            />
            {reviewError && <p className="form-error">{reviewError}</p>}
            <div className="review-actions">
              <Button onClick={() => setReview(undefined)}>取消</Button>
              <Button onClick={() => void submitReview("request_changes")} loading={w.busy}>
                记录需要修改
              </Button>
              <Button type="primary" onClick={() => void submitReview("confirm")} loading={w.busy}>
                确认复核意见
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <StartModal
        open={startOpen}
        count={confirmedIds.length}
        existing
        busy={w.busy}
        close={() => setStartOpen(false)}
        start={() => void startVerification()}
      />
    </div>
  );
}

function SummaryCard({
  label: text,
  value,
  hint,
  tone,
  onClick,
  active,
}: {
  label: string;
  value: number;
  hint: string;
  tone: string;
  onClick: () => void;
  active: boolean;
}) {
  return (
    <button className={`check-summary tone-${tone}${active ? " active" : ""}`} onClick={onClick}>
      <span>{text}</span>
      <strong>{value}</strong>
      <small>{hint}</small>
    </button>
  );
}

function CheckDetail({
  item,
  close,
  openReview,
}: {
  item: Bag;
  close: () => void;
  openReview: () => void;
}) {
  const w = useWorkspace();
  const requirement = w.requirements.find((r) => r.requirement_id === item.requirement_id);
  const view = checkView(item);
  const candidates: Material[] = ((item.result?.candidate_material_ids || []) as string[])
    .map((id) => w.materials.find((m) => m.material_id === id))
    .filter((m: Material | undefined): m is Material => !!m);
  const { candidateCount, catalogCount } = candidateCounts(item.result, candidates);
  const explanation =
    item.result?.check_state === "needs_review" && candidateCount === 0
      ? catalogCount > 0
        ? "目录里的材料还没有经过人工确认，暂时不能作为这条要求的证明。"
        : "还没有上传可以核对的材料。"
      : view.explanation;
  const conditionMap = new Map((requirement?.conditions || []).map((c) => [c.condition_key, c]));
  const conditionRows = (item.result?.condition_results || []) as Bag[];
  const repeatedUnknown =
    conditionRows.length > 1 &&
    conditionRows.every((c) => c.state === "unknown") &&
    new Set(conditionRows.map((c) => cleanText(c.reason))).size === 1;
  const anyNoRefs = conditionRows.some((c) => !(c.evidence_refs || []).length);
  const allNoRefs = conditionRows.length > 0 && conditionRows.every((c) => !(c.evidence_refs || []).length);
  const supplements = item.result?.supplement_requests || [];
  const conflicts = item.result?.conflicts || [];

  return (
    <div className="detail-content">
      <h2>{cleanText(requirement?.title) || "未命名要求"}</h2>
      <div className="mini-tags">
        <Status value={item.result?.check_state || item.action_state} meta={view.meta} />
        <Status value={item.validity} meta={validityStatus(item.validity)} />
        <Status
          value={item.review_state}
          meta={
            item.review_state === "confirmed"
              ? { label: "人工复核：已完成", tone: "success" }
              : { label: "人工复核：未完成", tone: "neutral" }
          }
        />
        {requirement && <Tag bordered={false} className="mini-tag">{label(requirement.category)}</Tag>}
      </div>
      <p className="detail-lead">{explanation}</p>
      {item.validity === "stale" && (
        <Alert
          type="warning"
          showIcon
          message="这条结果已经过期"
          description={cleanText(item.stale_reason || "项目内容变化后，需要按当前材料重新核验。")}
        />
      )}

      <section className="detail-section">
        <h3>逐条件核对</h3>
        {item.result?.condition_results?.length ? (
          <>
            <ul className="condition-checks">
              {item.result.condition_results.map((c: Bag, i: number) => {
                const condition = conditionMap.get(c.condition_key);
                const refs = (c.evidence_refs || []) as Ref[];
                return (
                  <li key={`${c.condition_key}-${i}`}>
                    <div className="condition-check-head">
                      <strong>{condition ? cleanText(condition.description) : `核验条件 ${i + 1}`}</strong>
                      <Status value={c.state} meta={conditionMeta[c.state] || conditionMeta.unknown} />
                    </div>
                    {!repeatedUnknown && <p>{conditionReason(c.reason)}</p>}
                    {refs.length > 0 && <References refs={refs} open={w.source} compact />}
                  </li>
                );
              })}
            </ul>
            {repeatedUnknown ? (
              <p className="muted condition-note">
                这些条件都还没有可确认的证据{allNoRefs ? "，也没有标页码" : ""}；需要人工对照材料逐条核对。
              </p>
            ) : (
              anyNoRefs && (
                <p className="muted condition-note">没有标页码的条件，需要人工在材料中查找对应位置。</p>
              )
            )}
          </>
        ) : (
          <p className="muted">系统没有拆分逐条件结果，请结合结论说明和下方材料核对。</p>
        )}
      </section>

      {conflicts.length > 0 && (
        <section className="detail-section">
          <h3>条款疑问</h3>
          <ul className="plain-list warning-list">
            {conflicts.map((text: string, i: number) => (
              <li key={i}>{cleanText(text)}</li>
            ))}
          </ul>
        </section>
      )}

      {supplements.length > 0 && (
        <section className="detail-section">
          <h3>建议补充的材料</h3>
          <div className="supplement-list">
            {supplements.map((request: Bag, i: number) => (
              <div className="supplement-item" key={i}>
                <strong>{materialType(request.material_type) || "证明材料"}</strong>
                <p>{cleanText(request.required_content)}</p>
                <span className="muted">适用主体：{label(request.subject) || "未说明"}</span>
              </div>
            ))}
          </div>
          <Button onClick={() => { close(); w.operation(); }}>去补充材料</Button>
        </section>
      )}

      {candidates.length > 0 && candidateCount > 0 && (
        <section className="detail-section">
          <h3>相关材料</h3>
          <div className="candidate-materials">
            {candidates.slice(0, 12).map((m) => (
              <div className="candidate-material" key={m.material_id}>
                <span className="candidate-icon">▤</span>
                <div>
                  <strong>{cleanText(m.title)}</strong>
                  <span>{label(m.material_type)} · {m.extraction_state === "usable" ? "可使用" : "待核对"}</span>
                </div>
              </div>
            ))}
          </div>
          {candidateCount > 12 && <p className="muted">另有 {candidateCount - 12} 份材料，可在材料库中查看。</p>}
          <p className="muted">这些材料与要求相关，不代表已经满足；最终看逐条件结论和人工复核。</p>
        </section>
      )}
      {item.result && candidateCount === 0 && (
        <section className="detail-section">
          <h3>相关材料</h3>
          <p className="muted">
            {catalogCount > 0
              ? `目录中的 ${catalogCount} 份材料目前都不能直接作为这条要求的证明。可以逐份核对，或补充更明确的证明材料。`
              : "还没有上传可核对的材料。"}
          </p>
        </section>
      )}

      {item.action_reason && (
        <section className="detail-section">
          <h3>下一步</h3>
          <div className="next-action-box">
            <Status value={item.action_state} meta={actionStatus(item.action_state)} />
            <p>{actionReasonText(item.action_reason)}</p>
          </div>
        </section>
      )}

      <div className="drawer-actions">
        <Button onClick={() => { close(); w.operation(); }}>补充 / 替换材料</Button>
        {item.result && item.validity === "current" && (
          <Button type="primary" disabled={w.busy} onClick={openReview}>
            记录复核
          </Button>
        )}
      </div>
    </div>
  );
}

function StartModal({
  open,
  count,
  existing,
  busy,
  close,
  start,
}: {
  open: boolean;
  count: number;
  existing: boolean;
  busy: boolean;
  close: () => void;
  start: () => void;
}) {
  return (
    <Modal
      title={existing ? "重新核验已确认要求" : "开始逐项核验"}
      open={open}
      onCancel={close}
      footer={null}
      width={520}
    >
      <p className="review-help">
        将核验 {count} 条已确认的资格/商务要求。系统会按当前材料重新计算，已有结果会保留为历史记录。
        处理可能需要一些时间，页面会自动更新。
      </p>
      <Alert
        type="info"
        showIcon
        message="核验不会修改招标要求，也不会替你做出最终投标决定"
        description="材料仍待核对、解析失败或证据不足时，结果会保守显示为待确认，而不是直接判为支持。"
      />
      <div className="review-actions">
        <Button onClick={close}>取消</Button>
        <Button type="primary" loading={busy} disabled={!count} onClick={start}>
          {existing ? "开始重新核验" : "开始核验"}
        </Button>
      </div>
    </Modal>
  );
}
