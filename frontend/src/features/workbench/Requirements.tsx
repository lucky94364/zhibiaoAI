import { useState } from "react";
import {
  Alert,
  Button,
  Card,
  Input,
  Modal,
  Segmented,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import TenderProgress from "./TenderIntake";
import Checklist from "./Checklist";
import type { Requirement } from "../../api/types";
import {
  Details,
  label,
  mutation,
  References,
  Status,
  useWorkspace,
} from "./shared";
/** Render server-owned all/any nesting without changing condition semantics.
 * Full operators, values, units and references remain in the detail record. */
function logicText(
  logic: Requirement["logic"],
  conditions: Requirement["conditions"],
): string {
  if (typeof logic === "string")
    return (
      conditions.find((c) => c.condition_key === logic)?.description || logic
    );
  if (!logic || typeof logic !== "object" || Array.isArray(logic))
    return "逻辑结构未知，请查看原始记录";
  const kind = Array.isArray(logic.all) ? "all" : "any";
  const children = logic?.[kind];
  if (!Array.isArray(children)) return "逻辑结构未知，请查看原始记录";
  return `${kind === "all" ? "全部满足" : "任一满足"}（${children.map((child) => logicText(child, conditions)).join("；")}）`;
}
export default function Requirements() {
  const w = useWorkspace(),
    [selected, setSelected] = useState<React.Key[]>([]),
    [filter, setFilter] = useState("all"),
    [edit, setEdit] = useState<Requirement>(),
    [text, setText] = useState(""),
    [view, setView] = useState<"checklist" | "clauses">("checklist"),
    [invalid, setInvalid] = useState(""),
    [review, setReview] = useState<Requirement>(),
    [note, setNote] = useState(""),
    [reviewRevision, setReviewRevision] = useState(w.project.input_revision);
  const technicalIds = new Set(
    (w.checklist?.excluded || [])
      .filter((row) => row.reason === "technical")
      .map((row) => row.requirement_id),
  );
  const items = w.requirements.filter(
    (r) =>
      filter === "all" ||
      [
        r.category,
        r.review_state,
        r.handling_type,
        r.requirement_domain,
      ].includes(filter),
  );
  function begin(r: Requirement) {
    setEdit(r);
    const {
      requirement_id,
      revision,
      content_hash,
      review_state,
      ...candidate
    } = r;
    setText(JSON.stringify(candidate, null, 2));
    setInvalid("");
  }
  return (
    <>
      <TenderProgress />
      <div className="page-heading">
        <div>
          <Typography.Title level={3}>要求清单</Typography.Title>
          <p>
            {view === "checklist"
              ? "按资格与商务核验项组织；每一项保留来源要求、页码和证明材料，技术评审本次不纳入。"
              : "领域、业务影响与处理方式分开记录。确认仅针对当前要求版本。"}
          </p>
        </div>
        {view === "clauses" && (
          <Button
            type="primary"
            disabled={w.busy || !selected.length}
            onClick={() =>
              void w.mutate(
                mutation(`/projects/${w.project.project_id}/verifications`, {
                  requirement_ids: selected,
                  expected_input_revision: w.project.input_revision,
                }),
              )
            }
          >
            核验所选范围（{selected.length}）
          </Button>
        )}
      </div>
      <Card title="提取范围与覆盖" className="section-gap">
        {w.extraction ? (
          <>
            <Alert
              type={w.extraction.coverage?.complete ? "info" : "warning"}
              message={
                w.extraction.coverage?.complete
                  ? "处理对账完整，语义仍需复核"
                  : "提取存在缺口，不能宣称要求已全部提取"
              }
              description={
                <>
                  <span>
                    处理块{" "}
                    {w.extraction.coverage?.processed_block_ids?.length ??
                      "见详情"}{" "}
                    / 输入块{" "}
                    {w.extraction.coverage?.input_block_ids?.length ?? "见详情"}
                    ；未解决{" "}
                    {w.extraction.coverage?.unresolved_block_ids?.length ??
                      "见详情"}
                  </span>
                  <Details
                    value={w.extraction}
                    title="范围、全部覆盖与未解决来源"
                  />
                </>
              }
            />
            <Status
              value={
                w.extraction.is_simulated ? "模拟AI" : w.extraction.provider
              }
            />
          </>
        ) : (
          <p>尚无已发布要求提取。请在文件与材料页上传招标文件、解析后提取。</p>
        )}
      </Card>
      <Segmented
        className="section-gap"
        value={view}
        onChange={(value) => setView(value as "checklist" | "clauses")}
        options={[
          { label: "核验清单（项目交付视图）", value: "checklist" },
          { label: `全部条款（${w.requirements.length}）`, value: "clauses" },
        ]}
      />
      {view === "checklist" ? (
        <Checklist data={w.checklist} open={w.source} />
      ) : (
        <>
      <Alert
        className="section-gap"
        type="info"
        showIcon
        message="全部条款包含技术评审原文；核验清单不包含技术评审"
        description="这里保留已发布要求用于追溯和修订，不代表技术评审已纳入本次清单。需要按资格/商务项验收时请切换到核验清单。"
      />
      <Space className="section-gap">
        <Select
          aria-label="要求筛选"
          value={filter}
          onChange={setFilter}
          style={{ width: 180 }}
          options={[
            "all",
            "pending",
            "confirmed",
            "stale",
            "eligibility",
            "disqualification",
            "scoring",
            "submission",
            "delivery",
            "supplier",
            "commercial",
            "evidence",
            "response",
            "future_obligation",
            "unknown",
          ].map((v) => ({
            value: v,
            label: v === "all" ? "全部要求" : label(v),
          }))}
        />
        <Button onClick={() => void w.refresh()}>刷新清单</Button>
        <span className="muted">
          所选项定义报告范围，受影响重检由服务端决定
        </span>
      </Space>
      <Table
        rowKey="requirement_id"
        dataSource={items}
        scroll={{ x: 1050 }}
        rowSelection={{ selectedRowKeys: selected, onChange: setSelected }}
        pagination={{ pageSize: 15 }}
        columns={[
          {
            title: "要求 / 版本",
            width: 280,
            render: (_, r) => (
              <>
                <strong>{r.title}</strong>
                {technicalIds.has(r.requirement_id) && (
                  <Tag color="orange">技术评审 · 清单外</Tag>
                )}
                <div className="muted">
                  {r.requirement_id} · r{r.revision}
                </div>
                <References refs={r.source_refs} open={w.source} limit={3} />
              </>
            ),
          },
          {
            title: "领域 / 影响 / 阶段",
            render: (_, r) => (
              <Space direction="vertical">
                <Status value={r.requirement_domain} />
                <Status value={r.category} />
                <Status value={r.phase} />
              </Space>
            ),
          },
          {
            title: "处理方式 / 主体",
            render: (_, r) => (
              <>
                <Status value={r.handling_type} />
                <p>{r.subject_role}</p>
                <small>{r.proof_forms.join("、")}</small>
              </>
            ),
          },
          {
            title: "疑问 / 条件",
            render: (_, r) => (
              <>
                <p>{r.ambiguities.join("；") || "未记录疑问"}</p>
                <p>{logicText(r.logic, r.conditions)}</p>
                <Details
                  value={{
                    logic: r.logic,
                    conditions: r.conditions,
                    expected_material_types: r.expected_material_types,
                  }}
                  title="条件逻辑 / 预期材料"
                />
              </>
            ),
          },
          {
            title: "复核",
            render: (_, r) => (
              <>
                <Status value={r.review_state} />
                <Space>
                  <Button
                    size="small"
                    disabled={w.busy}
                    onClick={() => begin(r)}
                  >
                    修订
                  </Button>
                  <Button
                    size="small"
                    disabled={w.busy || r.review_state === "stale"}
                    onClick={() => {
                      setReview(r);
                      setReviewRevision(w.project.input_revision);
                      setNote("");
                    }}
                  >
                    逐项复核
                  </Button>
                </Space>
              </>
            ),
          },
        ]}
        expandable={{
          expandedRowRender: (r) => (
            <>
              {r.conditions.map((c, i) => (
                <div className="source-block" key={i}>
                  <b>
                    {c.condition_key} · {c.description}
                  </b>
                  <References refs={c.source_refs} open={w.source} limit={3} />
                </div>
              ))}
              <Details value={r} />
            </>
          ),
        }}
      />
        </>
      )}
      <Modal
        title={`修订要求 · r${edit?.revision}`}
        open={!!edit}
        onCancel={() => setEdit(undefined)}
        footer={null}
        width={800}
      >
        {w.notice}
        <Alert
          type="info"
          message="保存产生新版本；原确认保留且过期。原文引用必须仍可追溯。"
        />
        <p>结构化编辑保留全部条件、逻辑和来源；不会猜测字段映射。</p>
        <Input.TextArea
          aria-label="要求结构化修订"
          rows={20}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        {invalid && <Alert type="error" message={invalid} />}
        <Button
          type="primary"
          loading={w.busy}
          onClick={async () => {
            try {
              const candidate = JSON.parse(text);
              if (
                edit &&
                (await w.mutate(
                  mutation(
                    `/requirements/${edit.requirement_id}`,
                    { expected_revision: edit.revision, candidate },
                    "PUT",
                  ),
                ))
              )
                setEdit(undefined);
            } catch (e) {
              setInvalid((e as Error).message);
            }
          }}
        >
          保存新版本
        </Button>
      </Modal>
      <Modal
        title="逐项要求复核"
        open={!!review}
        onCancel={() => setReview(undefined)}
        footer={null}
      >
        {w.notice}
        <p>
          {review?.title} · r{review?.revision}
        </p>
        <p>{review?.ambiguities.join("；")}</p>
        <Input.TextArea
          aria-label="要求复核意见"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="保留疑问和复核意见"
        />
        <Space className="section-gap">
          {["confirm", "request_changes"].map((decision) => (
            <Button
              key={decision}
              loading={w.busy}
              onClick={async () => {
                if (
                  review &&
                  (await w.mutate(
                    mutation(`/projects/${w.project.project_id}/reviews`, {
                      target_kind: "requirement",
                      target_id: review.requirement_id,
                      target_revision: review.revision,
                      expected_input_revision: reviewRevision,
                      decision,
                      note,
                    }),
                  ))
                )
                  setReview(undefined);
              }}
            >
              {decision === "confirm" ? "确认当前版本" : "记录需修改"}
            </Button>
          ))}
        </Space>
      </Modal>
    </>
  );
}
