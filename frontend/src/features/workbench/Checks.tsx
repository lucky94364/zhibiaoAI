import { useState } from "react";
import {
  Alert,
  Button,
  Card,
  Drawer,
  Input,
  Modal,
  Space,
  Table,
  Typography,
} from "antd";
import type { Bag } from "../../api/types";
import { Details, mutation, References, Status, useWorkspace } from "./shared";
export default function Checks() {
  const w = useWorkspace(),
    [item, setItem] = useState<Bag>(),
    [review, setReview] = useState<Bag>(),
    [note, setNote] = useState(""),
    [reviewRevision, setReviewRevision] = useState(w.project.input_revision);
  const matrix = w.matrix;
  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={3}>核验与待办</Typography.Title>
          <p>
            业务结论、有效性与人工复核分别展示。待响应与未来履约不会成为资格失败。
          </p>
        </div>
        <Button type="primary" onClick={() => w.operation()}>
          补材 / 替换
        </Button>
      </div>
      <div className="stats">
        <Card>
          <span>核验结果</span>
          <strong>{matrix.items.filter((i) => i.result).length}</strong>
        </Card>
        <Card>
          <span>独立待办</span>
          <strong>{matrix.items.filter((i) => !i.result).length}</strong>
        </Card>
        <Card>
          <span>过期 / 待重检</span>
          <strong>
            {matrix.items.filter((i) => i.validity !== "current").length}
          </strong>
        </Card>
      </div>
      <Alert
        type={matrix.has_stale ? "warning" : "info"}
        message={
          matrix.has_stale
            ? "存在过期或待重检条目，请按当前输入重新核验"
            : "以下状态由后端当前矩阵返回"
        }
        description={`输入版本 ${matrix.input_revision} · ${matrix.verification_job_id || "尚无当前核验"} · ${matrix.is_simulated ? "模拟AI结果" : "模式以每条结果provider为准"}`}
      />
      <Details
        value={matrix.coverage}
        title="报告范围、要求提取缺口与材料覆盖"
      />
      <Table
        rowKey={(i) => i.requirement_id}
        dataSource={matrix.items}
        pagination={{ pageSize: 15 }}
        scroll={{ x: 1000 }}
        columns={[
          {
            title: "要求",
            width: 260,
            render: (_, i) => (
              <>
                <strong>
                  {w.requirements.find(
                    (r) => r.requirement_id === i.requirement_id,
                  )?.title || i.requirement_id}
                </strong>
                <div className="muted">
                  {i.requirement_id} · r{i.requirement_revision}
                </div>
              </>
            ),
          },
          {
            title: "业务结论",
            render: (_, i) =>
              i.result ? (
                <>
                  <Status value={i.result.check_state} />
                  <small>
                    {i.result.is_simulated ? "模拟AI" : i.result.provider}
                  </small>
                </>
              ) : (
                <span>当前不核验 · 待办</span>
              ),
          },
          {
            title: "有效 / 人工状态",
            render: (_, i) => (
              <>
                <Status value={i.validity} />
                <Status value={i.review_state} />
                <Status value={i.binding_kind} />
              </>
            ),
          },
          {
            title: "下一步 / 原因",
            render: (_, i) => (
              <>
                <Status value={i.action_state} />
                <p>
                  {i.action_reason ||
                    i.stale_reason ||
                    i.reuse_reason ||
                    "查看逐条件详情"}
                </p>
              </>
            ),
          },
          {
            title: "操作",
            render: (_, i) => (
              <Space direction="vertical">
                <Button size="small" onClick={() => setItem(i)}>
                  原因与来源
                </Button>
                {i.result && (
                  <Button
                    size="small"
                    disabled={w.busy || i.validity !== "current"}
                    onClick={() => {
                      setReview(i);
                      setReviewRevision(w.project.input_revision);
                      setNote("");
                    }}
                  >
                    记录复核
                  </Button>
                )}
              </Space>
            ),
          },
        ]}
        locale={{
          emptyText: "尚无核验矩阵，请在要求清单选择已确认要求进行核验",
        }}
      />
      <Drawer
        width={820}
        title="逐条件核验与来源"
        open={!!item}
        onClose={() => setItem(undefined)}
      >
        {item && (
          <>
            <Status value={item.validity} />
            <Status value={item.review_state} />
            <Status value={item.result?.check_state || item.action_state} />
            <p>
              {item.action_reason || item.stale_reason || item.reuse_reason}
            </p>
            {item.result?.condition_results?.map((c: Bag, i: number) => (
              <Card key={i} title={c.condition_key} className="section-gap">
                <Status value={c.state} />
                <p>{c.reason}</p>
                <References refs={c.evidence_refs} open={w.source} />
              </Card>
            ))}
            {item.result?.candidate_material_ids?.length > 0 && (
              <p>候选材料：{item.result.candidate_material_ids.join("、")}</p>
            )}
            <Details value={item.result?.conflicts || []} title="冲突" />
            <Details value={item.result?.issues || []} title="问题" />
            <Details
              value={item.result?.provenance}
              title="规则、模型、覆盖和独立证据单位"
            />
            <Details value={item} title="完整后端条目及来源绑定" />
          </>
        )}
      </Drawer>
      <Modal
        title="记录核验复核"
        open={!!review}
        onCancel={() => setReview(undefined)}
        footer={null}
      >
        {w.notice}
        <Alert
          type="info"
          message="确认只改变复核信息。needs_review、不支持或缺失的业务结论会保留。"
        />
        <p>
          当前业务结论：
          <Status value={review?.result?.check_state} />
        </p>
        <Input.TextArea
          aria-label="核验复核意见"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="复核意见与仍待解决的问题"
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
                      target_kind: "check",
                      target_id: review.result.check_id,
                      target_revision: null,
                      expected_input_revision: reviewRevision,
                      decision,
                      note,
                    }),
                  ))
                )
                  setReview(undefined);
              }}
            >
              {decision === "confirm" ? "确认复核信息" : "记录需修改"}
            </Button>
          ))}
        </Space>
      </Modal>
    </>
  );
}
