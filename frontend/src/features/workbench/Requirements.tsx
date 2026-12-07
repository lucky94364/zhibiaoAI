import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import { useNavigate } from "react-router-dom";
import TenderProgress from "./TenderIntake";
import Checklist from "./Checklist";
import type { Requirement } from "../../api/types";
import { mutation, References, useWorkspace } from "./shared";
import {
  cleanText,
  label,
  readable,
  reviewStatus,
  Status,
  userNotes,
} from "./presentation";

/** 把服务端的 all/any 条件树翻译成自然语言，不改变条件语义。 */
function logicText(logic: Requirement["logic"], conditions: Requirement["conditions"]): string {
  if (typeof logic === "string")
    return conditions.find((c) => c.condition_key === logic)?.description || "按原文要求判断";
  if (!logic || typeof logic !== "object" || Array.isArray(logic))
    return "条件关系需要人工核对";
  const kind = Array.isArray(logic.all) ? "all" : Array.isArray(logic.any) ? "any" : null;
  if (!kind) return "条件关系需要人工核对";
  const children = logic[kind];
  if (!Array.isArray(children)) return "条件关系需要人工核对";
  return `${kind === "all" ? "需要同时满足" : "满足任一项即可"}：${children
    .map((child: unknown) => logicText(child as Requirement["logic"], conditions))
    .join("；")}`;
}

/** 详情页的条件已经逐条列出，这里只说明条件之间怎么组合，不重复粘贴条件文字。 */
function logicRelation(logic: Requirement["logic"]): string {
  if (!logic || typeof logic !== "object" || Array.isArray(logic)) return "";
  if (Array.isArray(logic.all)) return `需要同时满足以上 ${logic.all.length} 项条件。`;
  if (Array.isArray(logic.any)) return "满足以上任一项即可。";
  return "";
}

const CATEGORY_OPTIONS = [
  { value: "eligibility", label: "资格条件" },
  { value: "disqualification", label: "否决项" },
  { value: "scoring", label: "评分项" },
  { value: "submission", label: "投标文件要求" },
  { value: "delivery", label: "交付与履约" },
  { value: "unknown", label: "待确认" },
];

export default function Requirements() {
  const w = useWorkspace();
  const navigate = useNavigate();
  const [selected, setSelected] = useState<React.Key[]>([]);
  const [view, setView] = useState<"checklist" | "clauses">("checklist");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [detail, setDetail] = useState<Requirement>();
  const [edit, setEdit] = useState<Requirement>();
  const [review, setReview] = useState<Requirement>();
  const [note, setNote] = useState("");
  const [reviewRevision, setReviewRevision] = useState(w.project.input_revision);
  const [reviewError, setReviewError] = useState("");
  const [form] = Form.useForm();

  const technicalIds = new Set(
    (w.checklist?.excluded || []).filter((row) => row.reason === "technical").map((row) => row.requirement_id),
  );

  useEffect(() => {
    if (!edit) return;
    form.setFieldsValue({
      title: edit.title,
      category: edit.category,
      requirement_domain: edit.requirement_domain,
      handling_type: edit.handling_type,
      phase: edit.phase,
      subject_role: edit.subject_role,
      proof_forms: edit.proof_forms,
      expected_material_types: edit.expected_material_types,
      ambiguities: edit.ambiguities,
    });
  }, [edit, form]);

  const filtered = w.requirements.filter((r) => {
    if (statusFilter !== "all" && r.review_state !== statusFilter) return false;
    if (categoryFilter !== "all" && r.category !== categoryFilter) return false;
    if (query.trim()) {
      const text = [
        r.title,
        r.subject_role,
        r.proof_forms.join(" "),
        r.ambiguities.join(" "),
        r.conditions.map((c) => c.description).join(" "),
      ]
        .join(" ")
        .toLowerCase();
      if (!text.includes(query.trim().toLowerCase())) return false;
    }
    return true;
  });

  function beginReview(r: Requirement) {
    setReview(r);
    setReviewRevision(w.project.input_revision);
    setNote("");
    setReviewError("");
  }

  async function submitReview(decision: "confirm" | "request_changes") {
    if (!review) return;
    if (decision === "request_changes" && !note.trim()) {
      setReviewError("请说明需要修改什么，方便后续核对。");
      return;
    }
    const result = await w.mutate(
      mutation(`/projects/${w.project.project_id}/reviews`, {
        target_kind: "requirement",
        target_id: review.requirement_id,
        target_revision: review.revision,
        expected_input_revision: reviewRevision,
        decision,
        note: note.trim(),
      }),
    );
    if (result) setReview(undefined);
  }

  async function verifySelected() {
    if (!selected.length) return;
    const result = await w.mutate(
      mutation(`/projects/${w.project.project_id}/verifications`, {
        requirement_ids: selected,
        expected_input_revision: w.project.input_revision,
      }),
    );
    if (result) {
      setSelected([]);
      navigate(`/projects/${w.project.project_id}/checks`);
    }
  }

  const coverage = w.extraction?.coverage || {};
  const unresolved = coverage.unresolved_block_ids?.length || 0;
  const complete = coverage.complete === true;
  const stale = w.intake?.stage === "stale";
  const technicalExcluded = w.checklist?.summary.technical_excluded || 0;

  return (
    <div className="requirements-page">
      <TenderProgress />

      <div className="page-head">
        <div>
          <span className="eyebrow">招标要求</span>
          <h1>先确认要求，再核验材料</h1>
          <p>系统把招标原文整理成可执行的审查项。确认只表示你认可这条要求，不代表材料已经满足。</p>
        </div>
        {view === "clauses" && (
          <Button
            type="primary"
            size="large"
            disabled={w.busy || !selected.length}
            onClick={() => void verifySelected()}
          >
            核验已选 {selected.length ? `(${selected.length})` : ""}
          </Button>
        )}
      </div>

      {w.extraction && !stale ? (
        <div className={`extraction-banner ${complete ? "is-ok" : "is-warn"}`}>
          <span className="extraction-mark">{complete ? "✓" : "!"}</span>
          <div className="extraction-copy">
            <strong>{complete ? "原文已处理完整" : "还有原文没有处理完"}</strong>
            <p>
              {unresolved > 0
                ? `有 ${unresolved} 处原文还没有归入明确要求，清单可能不完整。`
                : complete
                  ? "原文中的资格与商务要求已整理为下方清单。"
                  : "原文还没有全部整理进清单，请结合原文复核。"}
            </p>
            {technicalExcluded > 0 && (
              <p className="muted">技术评审相关条款 {technicalExcluded} 条已单独保留，不进入本次资格/商务清单。</p>
            )}
          </div>
          {w.extraction.is_simulated && (
            <Status value="simulated" meta={{ label: "模拟 AI 整理", tone: "warning" }} />
          )}
        </div>
      ) : !w.extraction ? (
        <div className="soft-note">
          <span className="soft-note-mark">i</span>
          <p>还没有提取记录。上传招标文件后系统会自动提取；如果项目里已经有招标文件，可以在“材料库”中选择文件重新提取。</p>
        </div>
      ) : null}

      <div className="view-switch">
        <button className={view === "checklist" ? "active" : ""} onClick={() => setView("checklist")}>
          核验清单
          <span>{w.checklist?.summary.checklist_items || 0}</span>
        </button>
        <button className={view === "clauses" ? "active" : ""} onClick={() => setView("clauses")}>
          全部要求
          <span>{w.requirements.length}</span>
        </button>
      </div>

      {view === "checklist" ? (
        <Checklist data={w.checklist} open={w.source} onShowClauses={() => setView("clauses")} />
      ) : (
        <div className="clause-view">
          <div className="soft-note">
            <span className="soft-note-mark">i</span>
            <p>
              这里保留全部已发布要求，包括技术评审原文，用于追溯和修订。技术评审条款可以查看原文，
              但不会进入本次资格/商务自动核验。
            </p>
          </div>

          <div className="filter-bar">
            <Input.Search
              allowClear
              placeholder="搜索要求、条件或疑问"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="search-input"
            />
            <Select
              value={statusFilter}
              onChange={setStatusFilter}
              options={[
                { value: "all", label: "全部状态" },
                { value: "pending", label: "待确认" },
                { value: "confirmed", label: "已确认" },
                { value: "stale", label: "需重新确认" },
              ]}
            />
            <Select
              value={categoryFilter}
              onChange={setCategoryFilter}
              options={[{ value: "all", label: "全部类别" }, ...CATEGORY_OPTIONS]}
            />
            {(query || statusFilter !== "all" || categoryFilter !== "all") && (
              <Button
                type="link"
                onClick={() => {
                  setQuery("");
                  setStatusFilter("all");
                  setCategoryFilter("all");
                }}
              >
                清除筛选
              </Button>
            )}
            <span className="filter-count">共 {filtered.length} 条</span>
          </div>

          <div className="table-note">
            勾选要纳入核验的要求；只有已确认的资格或商务要求才能勾选。
          </div>

          <Table
            rowKey="requirement_id"
            className="clause-table"
            dataSource={filtered}
            scroll={{ x: 980 }}
            rowSelection={{
              selectedRowKeys: selected,
              onChange: setSelected,
              getCheckboxProps: (r: Requirement) => ({
                disabled:
                  w.busy ||
                  r.review_state !== "confirmed" ||
                  technicalIds.has(r.requirement_id),
              }),
            }}
            pagination={{
              pageSize: 10,
              showSizeChanger: false,
              showTotal: (total) => `共 ${total} 条要求`,
            }}
            columns={[
              {
                title: "要求",
                width: 380,
                render: (_: unknown, r: Requirement) => (
                  <div className="requirement-cell">
                    <button className="link-title" onClick={() => setDetail(r)}>
                      {cleanText(r.title)}
                    </button>
                    <div className="mini-tags">
                      <Tag bordered={false} className="mini-tag">{label(r.category)}</Tag>
                      <Tag bordered={false} className="mini-tag">{label(r.requirement_domain)}</Tag>
                      <Tag bordered={false} className="mini-tag">{label(r.phase)}</Tag>
                      {technicalIds.has(r.requirement_id) && (
                        <Tag bordered={false} className="mini-tag is-muted">技术评审 · 清单外</Tag>
                      )}
                    </div>
                    <References refs={r.source_refs} open={w.source} limit={2} compact />
                  </div>
                ),
              },
              {
                title: "核验要点",
                width: 330,
                render: (_: unknown, r: Requirement) => (
                  <div className="clause-points">
                    <p>{cleanText(logicText(r.logic, r.conditions))}</p>
                    <span>
                      {r.proof_forms.length ? `需要：${r.proof_forms.map(cleanText).join("、")}` : "未指定证明材料"}
                    </span>
                  </div>
                ),
              },
              {
                title: "状态",
                width: 130,
                render: (_: unknown, r: Requirement) => (
                  <div className="status-stack">
                    <Status value={r.review_state} meta={reviewStatus(r.review_state)} />
                    {userNotes(r.ambiguities).length > 0 && (
                      <span className="tiny-warning">{userNotes(r.ambiguities).length} 处疑问</span>
                    )}
                  </div>
                ),
              },
              {
                title: "操作",
                width: 160,
                render: (_: unknown, r: Requirement) => (
                  <Space size={4}>
                    <Button size="small" onClick={() => setDetail(r)}>查看</Button>
                    <Button
                      size="small"
                      type="link"
                      disabled={w.busy || r.review_state === "stale"}
                      onClick={() => beginReview(r)}
                    >
                      {r.review_state === "confirmed" ? "重新确认" : "确认"}
                    </Button>
                  </Space>
                ),
              },
            ]}
            locale={{ emptyText: "没有符合筛选条件的要求" }}
          />
        </div>
      )}

      <Drawer
        width={680}
        open={!!detail}
        onClose={() => setDetail(undefined)}
        title={detail ? cleanText(detail.title) : "要求详情"}
        className="detail-drawer"
      >
        {detail && (
          <div className="detail-content">
            <div className="mini-tags">
              <Tag bordered={false} className="mini-tag">{label(detail.category)}</Tag>
              <Tag bordered={false} className="mini-tag">{label(detail.requirement_domain)}</Tag>
              <Tag bordered={false} className="mini-tag">{label(detail.handling_type)}</Tag>
              <Tag bordered={false} className="mini-tag">{label(detail.phase)}</Tag>
              <Status value={detail.review_state} meta={reviewStatus(detail.review_state)} />
            </div>

            {technicalIds.has(detail.requirement_id) && (
              <Alert
                type="info"
                showIcon
                message="这条要求属于技术评审，不在本次自动核验范围"
                description="仍可查看原文和确认要求文字，但不会出现在资格/商务核验清单中。"
              />
            )}

            <section className="detail-section">
              <h3>核验什么</h3>
              {detail.conditions.length ? (
                <ul className="condition-list">
                  {detail.conditions.map((condition, i) => (
                    <li key={`${detail.requirement_id}-condition-${i}`}>
                      <p>{cleanText(condition.description) || "条件说明待核对"}</p>
                      <div className="condition-meta">
                        <span>
                          要求：{readable(condition.expected)}
                          {condition.unit ? ` ${condition.unit}` : ""}
                        </span>
                        <References refs={condition.source_refs || []} open={w.source} limit={1} compact />
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">没有拆分出具体条件，请以原文为准。</p>
              )}
              {logicRelation(detail.logic) && (
                <p className="logic-line">{logicRelation(detail.logic)}</p>
              )}
            </section>

            <section className="detail-section">
              <h3>需要准备</h3>
              <div className="tag-line">
                {detail.proof_forms.length ? (
                  detail.proof_forms.map((value) => (
                    <Tag bordered={false} className="soft-tag" key={value}>{cleanText(value)}</Tag>
                  ))
                ) : (
                  <span className="muted">未指定证明材料，按原文判断。</span>
                )}
              </div>
              {detail.expected_material_types.length > 0 && (
                <p className="muted">可能涉及：{detail.expected_material_types.map(cleanText).join("、")}</p>
              )}
              <p className="muted">适用主体：{cleanText(detail.subject_role) || "未说明"}</p>
            </section>

            <section className="detail-section">
              <h3>需要确认的地方</h3>
              {userNotes(detail.ambiguities).length ? (
                <ul className="plain-list warning-list">
                  {userNotes(detail.ambiguities).map((item, i) => (
                    <li key={`${detail.requirement_id}-ambiguity-${i}`}>{item}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">没有记录疑问。</p>
              )}
            </section>

            <section className="detail-section">
              <h3>招标原文</h3>
              {detail.source_refs.length ? (
                detail.source_refs.slice(0, 3).map((ref, i) => (
                  <div className="quote-block" key={`${ref.block_id}-${i}`}>
                    <blockquote>{cleanText(ref.quote) || "原文摘录为空"}</blockquote>
                    <References refs={[ref]} open={w.source} compact />
                  </div>
                ))
              ) : (
                <p className="muted">这条要求没有可定位的原文来源，请谨慎使用。</p>
              )}
            </section>

            <div className="drawer-actions">
              <Button onClick={() => setEdit(detail)}>调整归类</Button>
              <Button type="primary" disabled={w.busy} onClick={() => beginReview(detail)}>
                {detail.review_state === "confirmed" ? "重新确认" : "确认这条要求"}
              </Button>
            </div>
          </div>
        )}
      </Drawer>

      <Modal
        title="调整要求归类"
        open={!!edit}
        onCancel={() => setEdit(undefined)}
        footer={null}
        width={680}
        destroyOnHidden
      >
        {edit && (
          <Form form={form} layout="vertical" onFinish={async (values) => {
            const { requirement_id, revision, content_hash, review_state, ...base } = edit;
            const candidate = {
              ...base,
              title: values.title?.trim() || edit.title,
              category: values.category,
              requirement_domain: values.requirement_domain,
              handling_type: values.handling_type,
              phase: values.phase,
              subject_role: values.subject_role?.trim() || "",
              proof_forms: values.proof_forms || [],
              expected_material_types: values.expected_material_types || [],
              ambiguities: values.ambiguities || [],
            };
            const result = await w.mutate(
              mutation(
                `/requirements/${requirement_id}`,
                { expected_revision: revision, candidate },
                "PUT",
              ),
            );
            if (result) setEdit(undefined);
          }}>
            <Alert
              type="info"
              showIcon
              message="这里只调整归类和说明"
              description="原文条件、来源页码和判断逻辑会原样保留。保存后会生成新版本，需要重新确认。"
            />
            <Form.Item name="title" label="要求标题" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <div className="two-cols">
              <Form.Item name="category" label="业务类别">
                <Select options={CATEGORY_OPTIONS} />
              </Form.Item>
              <Form.Item name="requirement_domain" label="要求领域">
                <Select options={[
                  { value: "supplier", label: "供应商资格" },
                  { value: "commercial", label: "商务要求" },
                  { value: "unknown", label: "待确认" },
                ]} />
              </Form.Item>
            </div>
            <div className="two-cols">
              <Form.Item name="handling_type" label="处理方式">
                <Select options={[
                  { value: "evidence", label: "已有证明材料" },
                  { value: "response", label: "需要编制响应" },
                  { value: "future_obligation", label: "未来履约事项" },
                  { value: "unknown", label: "待确认" },
                ]} />
              </Form.Item>
              <Form.Item name="phase" label="所处阶段">
                <Select options={[
                  { value: "bid", label: "投标阶段" },
                  { value: "delivery", label: "履约阶段" },
                  { value: "unknown", label: "待确认" },
                ]} />
              </Form.Item>
            </div>
            <Form.Item name="subject_role" label="适用主体">
              <Input placeholder="例如：投标人、中标人" />
            </Form.Item>
            <Form.Item name="proof_forms" label="证明材料">
              <Select mode="tags" placeholder="输入后回车添加" />
            </Form.Item>
            <Form.Item name="expected_material_types" label="可能涉及的材料">
              <Select mode="tags" placeholder="输入后回车添加" />
            </Form.Item>
            <Form.Item name="ambiguities" label="需要确认的地方">
              <Select mode="tags" placeholder="输入后回车添加" />
            </Form.Item>
            <div className="readonly-box">
              <b>原文条件（只读）</b>
              <ul className="plain-list">
                {edit.conditions.map((condition, i) => (
                  <li key={i}>
                    {cleanText(condition.description)}
                    {condition.expected != null ? `（要求：${readable(condition.expected)}${condition.unit ? ` ${condition.unit}` : ""}）` : ""}
                  </li>
                ))}
              </ul>
            </div>
            <div className="form-actions">
              <Button onClick={() => setEdit(undefined)}>取消</Button>
              <Button type="primary" htmlType="submit" loading={w.busy}>保存修改</Button>
            </div>
          </Form>
        )}
      </Modal>

      <Modal
        title={review?.review_state === "confirmed" ? "重新确认这条要求" : "确认这条要求"}
        open={!!review}
        onCancel={() => setReview(undefined)}
        footer={null}
        width={600}
        destroyOnHidden
      >
        {review && (
          <div className="review-modal">
            <h3>{cleanText(review.title)}</h3>
            <div className="mini-tags">
              <Tag bordered={false} className="mini-tag">{label(review.category)}</Tag>
              <Tag bordered={false} className="mini-tag">{label(review.handling_type)}</Tag>
              <Status value={review.review_state} meta={reviewStatus(review.review_state)} />
            </div>
            <p className="review-help">
              确认表示你认可这条要求的文字和归类；它不会改变材料核验结论，也不表示这项要求已经满足。
            </p>
            <label className="field-label" htmlFor="review-note">备注</label>
            <Input.TextArea
              id="review-note"
              rows={3}
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
                setReviewError("");
              }}
              placeholder="可选。若需要修改，请说明原因和修改建议。"
            />
            {reviewError && <p className="form-error">{reviewError}</p>}
            <div className="review-actions">
              <Button onClick={() => setReview(undefined)}>取消</Button>
              <Button
                onClick={() => void submitReview("request_changes")}
                loading={w.busy}
              >
                记录需要修改
              </Button>
              <Button
                type="primary"
                onClick={() => void submitReview("confirm")}
                loading={w.busy}
              >
                确认这条要求
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
