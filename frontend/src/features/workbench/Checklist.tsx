import { useState } from "react";
import { Alert, Button, Tag } from "antd";
import type { ChecklistExcluded, ChecklistItem, ChecklistProjection, Ref } from "../../api/types";
import { References, useWorkspace } from "./shared";
import { checkStatus, cleanText, label, metaOf, Status, userNotes } from "./presentation";

const reasonText: Record<ChecklistExcluded["reason"], string> = {
  technical: "技术评审（本次不纳入）",
  procedural: "程序性 / 递交事项",
  unprojected: "清单外条款",
  out_of_scope: "其他领域",
};

function itemStatus(item: ChecklistItem) {
  if (item.status === "missing") return { label: "缺少对应条款", tone: "danger" as const };
  if (item.status === "not_applicable") return { label: "不适用", tone: "neutral" as const };
  return { label: "待确认", tone: "warning" as const };
}

/** 核验清单是给人看的整理视图，不是第二套要求。
 * 每一项保留原文页码和关联要求，但页面不展示数据库 ID 或内部投影字段。
 */
export default function Checklist({
  data,
  open,
  onShowClauses,
}: {
  data: ChecklistProjection | null;
  open: (ref: Ref) => void;
  onShowClauses: () => void;
}) {
  const w = useWorkspace();
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  if (!data) {
    return (
      <div className="empty-panel section-gap">
        <div className="empty-illustration" aria-hidden="true">▤</div>
        <h3>核验清单还没有生成</h3>
        <p>可能需要求还没有提取完成，或当前项目还没有已发布的要求。</p>
        <Button type="primary" onClick={onShowClauses}>查看全部要求</Button>
      </div>
    );
  }
  if (data.status === "no_requirements") {
    return (
      <div className="empty-panel section-gap">
        <div className="empty-illustration" aria-hidden="true">▤</div>
        <h3>还没有可整理的要求</h3>
        <p>先完成招标文件识别和提取，清单会自动生成。</p>
        <Button onClick={onShowClauses}>查看全部要求</Button>
      </div>
    );
  }

  const allRefs = data.items.flatMap((item) => item.source_refs || []);
  const located = allRefs.filter((ref) => ref.page_index != null).length;
  const unlocated = allRefs.length - located;
  const pendingItems = data.items.filter((item) => item.status === "needs_review").length;
  const qualification = data.groups.find((g) => g.stage === "qualification")?.items.length || 0;
  const commercial = data.groups.find((g) => g.stage === "commercial")?.items.length || 0;
  const excludedByReason = data.excluded.reduce<Record<string, ChecklistExcluded[]>>((acc, row) => {
    (acc[row.reason] ||= []).push(row);
    return acc;
  }, {});
  const toggle = (key: string) =>
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  // 同一句疑问可能被投影到多个审查项；集中展示一次，避免每张卡片重复同一句话。
  const questionCounts = new Map<string, number>();
  data.groups.forEach((group) =>
    group.items.forEach((item) =>
      userNotes(item.questions).forEach((question) =>
        questionCounts.set(question, (questionCounts.get(question) || 0) + 1),
      ),
    ),
  );
  const sharedQuestions = [...questionCounts.entries()]
    .filter(([, count]) => count > 1)
    .sort((a, b) => b[1] - a[1]);
  const sharedSet = new Set(sharedQuestions.map(([question]) => question));

  return (
    <div className="checklist-view">
      <div className="summary-strip">
        <SummaryPill value={data.summary.checklist_items} label="审查项" />
        <SummaryPill value={qualification} label="资格性" />
        <SummaryPill value={commercial} label="商务" />
        <SummaryPill value={pendingItems} label="待确认" tone={pendingItems ? "warning" : undefined} />
        {!!data.summary.not_applicable_items && (
          <SummaryPill value={data.summary.not_applicable_items} label="不适用" />
        )}
      </div>

      <div className="soft-note">
        <span className="soft-note-mark">i</span>
        <p>
          清单按资格与商务审查项归并，方便逐项准备材料；技术评审没有纳入本次清单。
          清单是整理视图，不会改变原始要求，也不代表材料已经满足。
          {unlocated > 0
            ? ` 还有 ${unlocated} 处来源没有定位到页码，请人工对照原文。`
            : allRefs.length > 0
              ? " 每处来源都可以回到原文页码。"
              : ""}
        </p>
      </div>

      {sharedQuestions.length > 0 && (
        <section className="shared-questions">
          <div className="shared-questions-head">
            <strong>多条要求都涉及的疑问</strong>
            <span>建议先统一核对或向招标人澄清，避免逐条重复处理。</span>
          </div>
          <ul className="plain-list warning-list">
            {sharedQuestions.slice(0, 6).map(([question, count]) => (
              <li key={question}>
                {question}
                <span className="shared-count">涉及 {count} 项</span>
              </li>
            ))}
          </ul>
          {sharedQuestions.length > 6 && (
            <p className="muted">另有 {sharedQuestions.length - 6} 条共性疑问未展开。</p>
          )}
        </section>
      )}

      {data.groups.map((group) => (
        <section className="checklist-group" key={group.stage}>
          <div className="group-head">
            <div>
              <span className="eyebrow">{group.stage === "qualification" ? "资格性审查" : "商务审查"}</span>
              <h2>{group.title}</h2>
            </div>
            <span className="count-pill">{group.items.length} 项</span>
          </div>

          <div className="checklist-items">
            {group.items.map((item) => {
              const isOpen = expanded.has(item.item_key);
              const verification = item.verification;
              const verifiedCount =
                (verification?.counts?.supported || 0) +
                (verification?.counts?.missing || 0) +
                (verification?.counts?.needs_review || 0) +
                (verification?.counts?.partial || 0);
              const allQuestions = userNotes(item.questions);
              const questions = allQuestions.filter((question) => !sharedSet.has(question));
              const sharedCount = allQuestions.length - questions.length;
              const related = item.requirement_ids
                .map((id) => w.requirements.find((r) => r.requirement_id === id))
                .filter(Boolean);
              return (
                <article className={`checklist-item${isOpen ? " open" : ""}`} key={item.item_key}>
                  <div className="item-main">
                    <div className="item-no">{item.item_no}</div>
                    <div className="item-body">
                      <div className="item-title-row">
                        <h3>{item.title}</h3>
                        <div className="item-tags">
                          <Status value={item.status} meta={itemStatus(item)} />
                          <Status
                            value={verification?.status || "not_verified"}
                            meta={checkStatus(verification?.status || "not_verified")}
                          />
                        </div>
                      </div>
                      <p className="item-review">{cleanText(item.review_content)}</p>
                      {item.evidence_required.length > 0 && item.status !== "not_applicable" && (
                        <div className="evidence-line">
                          <b>需要材料</b>
                          <span>{item.evidence_required.map(cleanText).join("；")}</span>
                        </div>
                      )}
                      {questions.length > 0 && (
                        <div className="question-line">
                          <span className="question-mark">?</span>
                          <span>
                            {questions[0]}
                            {questions.length > 1 ? `（另有 ${questions.length - 1} 项疑问）` : ""}
                          </span>
                        </div>
                      )}
                      <div className="item-foot">
                        <References refs={item.source_refs} open={open} limit={2} compact />
                        {verification && verifiedCount > 0 && (
                          <span className="verification-mini">
                            支持 {verification.counts.supported || 0} · 缺少 {verification.counts.missing || 0} · 待复核{" "}
                            {verification.counts.needs_review || 0}
                          </span>
                        )}
                        <Button type="link" size="small" onClick={() => toggle(item.item_key)}>
                          {isOpen ? "收起" : "查看要求与原文"}
                        </Button>
                      </div>

                      {isOpen && (
                        <div className="item-detail">
                          {item.requirement_text && (
                            <div className="detail-block">
                              <h4>招标原文</h4>
                              <blockquote>{cleanText(item.requirement_text)}</blockquote>
                            </div>
                          )}
                          {questions.length > 0 && (
                            <div className="detail-block">
                              <h4>需要确认的地方</h4>
                              <ul className="plain-list">
                                {questions.map((question, i) => (
                                  <li key={`${item.item_key}-q-${i}`}>{question}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                          {questions.length === 0 && sharedCount > 0 && (
                            <div className="detail-block">
                              <p className="muted">这条要求涉及上方“多条要求都涉及的疑问”，请一并核对。</p>
                            </div>
                          )}
                          {item.score && (item.score.points != null || item.score.text) && (
                            <div className="detail-block">
                              <h4>原文分值</h4>
                              <p>
                                {item.score.points != null ? `${item.score.points} 分` : "分值见原文"}
                                {item.score.text ? ` · ${cleanText(item.score.text)}` : ""}
                              </p>
                            </div>
                          )}
                          <div className="detail-block">
                            <h4>关联的原文要求</h4>
                            {related.length ? (
                              <ul className="related-list">
                                {related.map((req) => (
                                  <li key={req!.requirement_id}>
                                    <span>{cleanText(req!.title)}</span>
                                    <Tag bordered={false} className="mini-tag">{label(req!.review_state)}</Tag>
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <p className="muted">这条审查项没有关联到具体原文要求。</p>
                            )}
                          </div>
                          {verification && (
                            <div className="detail-block">
                              <h4>核验概况</h4>
                              <p>{cleanText(verification.note)}</p>
                              <div className="count-chips">
                                {Object.entries(verification.counts || {})
                                  .filter(([, value]) => value > 0)
                                  .map(([key, value]) => (
                                    <span className="count-chip" key={key}>
                                      {checkStatus(key).label} {value}
                                    </span>
                                  ))}
                              </div>
                            </div>
                          )}
                          <Button size="small" onClick={onShowClauses}>
                            到全部要求中确认
                          </Button>
                        </div>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      ))}

      {data.excluded.length > 0 && (
        <details className="excluded-block">
          <summary>
            <span>未纳入本次清单的条款</span>
            <span className="muted">{data.excluded.length} 条，仍保留在全部要求中</span>
          </summary>
          <p className="excluded-note">
            技术评审按本次范围单独排除；程序性、清单外和其他领域条款不进入资格/商务核验清单，
            但不是删除，也不会被算成材料缺失。
          </p>
          <div className="excluded-groups">
            {Object.entries(excludedByReason).map(([reason, rows]) => (
              <div className="excluded-group" key={reason}>
                <div className="excluded-head">
                  <Tag bordered={false} className="mini-tag">{reasonText[reason as ChecklistExcluded["reason"]] || "其他"}</Tag>
                  <span>{rows.length} 条</span>
                </div>
                <ul>
                  {rows.map((row) => (
                    <li key={row.requirement_id}>
                      <span>{cleanText(row.title)}</span>
                      <span className="muted">{label(row.category)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </details>
      )}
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
