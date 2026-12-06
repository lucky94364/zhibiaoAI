import { Alert, Card, Col, Empty, Row, Space, Statistic, Table, Tag, Typography } from "antd";
import type {
  ChecklistExcluded,
  ChecklistItem,
  ChecklistProjection,
  Ref,
} from "../../api/types";
import { Details, References, Status } from "./shared";

const reasonText: Record<ChecklistExcluded["reason"], string> = {
  technical: "技术评审（本次不纳入）",
  procedural: "程序性/递交类",
  unprojected: "清单外条款",
  out_of_scope: "其他领域",
};

/** Render the read-only checklist projection. Every item still exposes the
 * requirement IDs and page-labelled refs that produced it; the projection is
 * a reviewer aid, not a second source of truth. */
export default function Checklist({
  data,
  open,
}: {
  data: ChecklistProjection | null;
  open: (ref: Ref) => void;
}) {
  if (!data)
    return (
      <Card className="section-gap">
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="后端尚未提供核验清单接口（如刚升级代码，请重启后端服务）"
        />
      </Card>
    );
  if (data.status === "no_requirements")
    return (
      <Card className="section-gap">
        <Alert
          type="info"
          showIcon
          message="暂无已发布要求，无法生成核验清单"
          description="请先解析招标文件并发布要求提取结果。"
        />
      </Card>
    );
  const allRefs = data.items.flatMap((item) => item.source_refs);
  const locatedRefs = allRefs.filter((ref) => ref.page_index != null).length;
  const columns = [
    {
      title: "编号 / 状态",
      width: 150,
      render: (_: unknown, item: ChecklistItem) => (
        <>
          <strong>{item.item_no}</strong>
          <div>
            <Status value={item.status} />
          </div>
        </>
      ),
    },
    {
      title: "审查内容 / 证明材料",
      width: 390,
      render: (_: unknown, item: ChecklistItem) => (
        <>
          <strong>{item.title}</strong>
          <p style={{ margin: "4px 0" }}>{item.review_content}</p>
          <small className="muted">
            证明材料：
            {item.status === "not_applicable"
              ? "不适用"
              : item.evidence_required.join("；") || "待确认"}
          </small>
          {item.questions.length > 0 && (
            <p style={{ marginBottom: 0 }}>
              <Tag color="gold">待确认</Tag>
              {item.questions[0]}
              {item.questions.length > 1 ? ` 等 ${item.questions.length} 项` : ""}
            </p>
          )}
        </>
      ),
    },
    {
      title: "核验结果",
      width: 180,
      render: (_: unknown, item: ChecklistItem) => {
        const verification = item.verification;
        if (!verification) return <Status value="not_verified" />;
        return (
          <>
            <Status value={verification.status} />
            <div className="muted">{verification.note}</div>
            <div className="muted">
              支持 {verification.counts.supported || 0} · 缺失{" "}
              {verification.counts.missing || 0} · 待复核{" "}
              {verification.counts.needs_review || 0}
            </div>
          </>
        );
      },
    },
    {
      title: "来源 / 页码",
      width: 330,
      render: (_: unknown, item: ChecklistItem) => (
        <>
          <References refs={item.source_refs} open={open} limit={3} />
          <div className="muted" style={{ marginTop: 4 }}>
            {item.status === "not_applicable"
              ? `不适用依据 · ${item.source_refs.length} 处来源`
              : `关联 ${item.requirement_ids.length} 条要求 · ${item.source_refs.length} 处来源`}
          </div>
        </>
      ),
    },
    {
      title: "分值（原文候选）",
      width: 185,
      render: (_: unknown, item: ChecklistItem) => {
        if (!item.score)
          return (
            <span className="muted">
              {item.stage === "qualification" ? "资格审查项，不计分" : "未识别分值，见原文"}
            </span>
          );
        const points = item.score.points;
        return (
          <Space wrap>
            {points != null ? (
              <Tag color="blue">{points} 分</Tag>
            ) : (
              <Tag>分值见原文</Tag>
            )}
            {item.score.candidates
              .filter((candidate) => candidate.value !== points)
              .map((candidate) => (
                <Tag
                  key={`${item.item_key}-${candidate.value}-${candidate.text}`}
                  title={candidate.text}
                >
                  {candidate.value} 分
                </Tag>
              ))}
            {item.score.text && (
              <Details value={item.score} title="分值原文与候选" />
            )}
          </Space>
        );
      },
    },
  ];
  return (
    <>
      <Alert
        className="section-gap"
        type="info"
        showIcon
        message="核验清单是只读投影，不是第二套要求"
        description={
          <div>
            由当前已发布要求实时生成；不写数据库、不改变要求或核验状态。技术评审内容按本次决定暂不纳入，相关条款只出现在下方排除清单中。页码为物理 PDF 页；P 为页脚印刷页签，二者不一致时以 PDF 页为准。
            <div className="muted" style={{ marginTop: 4 }}>
              来源物理页已定位 {locatedRefs} / {allRefs.length} 处；其余不猜页码，解析回填后自动更新。
            </div>
          </div>
        }
      />
      <Row gutter={16} className="section-gap">
        <Col span={6}>
          <Card size="small">
            <Statistic title="清单项" value={data.summary.checklist_items} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="关联已发布要求" value={data.summary.included_requirements} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="缺少对应条款"
              value={data.summary.missing_items}
              suffix={
                data.summary.not_applicable_items
                  ? `（不适用 ${data.summary.not_applicable_items}）`
                  : undefined
              }
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="技术评审已排除" value={data.summary.technical_excluded} />
          </Card>
        </Col>
      </Row>
      {data.groups.map((group) => (
        <Card
          key={group.stage}
          title={`${group.title}（${group.items.length} 项）`}
          className="section-gap"
        >
          <Table
            rowKey="item_key"
            size="small"
            dataSource={group.items}
            pagination={false}
            scroll={{ x: 1450 }}
            columns={columns}
            expandable={{
              expandedRowRender: (item) => (
                <>
                  {item.questions.length > 0 && (
                    <div>
                      <b>待确认事项</b>
                      <ul>
                        {item.questions.map((question) => (
                          <li key={question}>{question}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <div>
                    <b>来源原文</b>
                    <p>{item.requirement_text || "当前提取未提供原文摘录"}</p>
                  </div>
                  <div>
                    <b>关联要求 ID</b>
                    <p>{item.requirement_ids.join("、") || "无"}</p>
                  </div>
                  {item.verification && (
                    <div>
                      <b>核验明细（只读）</b>
                      <Table
                        size="small"
                        pagination={false}
                        rowKey={(row) => `${row.requirement_id}-${row.check_id || "none"}`}
                        dataSource={item.verification.requirement_results}
                        columns={[
                          { title: "要求", dataIndex: "requirement_id" },
                          {
                            title: "结论",
                            dataIndex: "check_state",
                            render: (value) => <Status value={value || "not_verified"} />,
                          },
                          { title: "有效性", dataIndex: "validity" },
                          { title: "待办", dataIndex: "action_state" },
                        ]}
                      />
                      <p className="muted">{item.verification.note}</p>
                    </div>
                  )}
                  <Details value={item} title="清单项完整投影" />
                </>
              ),
            }}
          />
        </Card>
      ))}
      <Card
        title={`未纳入清单的当前条款（${data.excluded.length}）`}
        className="section-gap"
      >
        <Alert
          type="warning"
          showIcon
          message="这些条款仍保留在“全部条款”中，不是删除"
          description="技术评审按本次范围排除；程序性、清单外和其他领域条款不进入资格/商务核验清单，但仍可按原文追溯。"
        />
        <Table
          rowKey="requirement_id"
          size="small"
          dataSource={data.excluded}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          columns={[
            { title: "排除原因", width: 190, render: (_, row: ChecklistExcluded) => <Tag>{reasonText[row.reason]}</Tag> },
            { title: "条款", render: (_, row: ChecklistExcluded) => <Typography.Text>{row.title}</Typography.Text> },
            { title: "类别", width: 100, dataIndex: "category" },
          ]}
        />
      </Card>
    </>
  );
}
