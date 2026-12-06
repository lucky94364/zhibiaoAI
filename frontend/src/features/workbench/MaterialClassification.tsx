import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Row,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import { get } from "../../api/client";
import type {
  ClassifiedMaterialNode,
  ChecklistItemCoverage,
  CoverageState,
  MaterialClassificationPreview,
  MaterialBucket,
} from "../../api/types";
import { Details, label, Status, useWorkspace } from "./shared";

const coverageText: Record<CoverageState, string> = {
  linked: "已关联材料",
  missing: "无直接材料",
  not_applicable: "不适用",
};
const coverageColor: Record<CoverageState, string | undefined> = {
  linked: "blue",
  missing: "gold",
  not_applicable: undefined,
};

function MaterialNodes({ materials }: { materials: ClassifiedMaterialNode[] }) {
  return (
    <Table
      rowKey="material_id"
      size="small"
      pagination={false}
      dataSource={materials}
      columns={[
        {
          title: "材料节点",
          render: (_: unknown, material: ClassifiedMaterialNode) => (
            <>
              <strong>{material.title}</strong>
              <div className="muted">
                <code>{material.material_id}</code>
              </div>
            </>
          ),
        },
        {
          title: "类型 / 关系",
          width: 190,
          render: (_: unknown, material: ClassifiedMaterialNode) => (
            <Space wrap>
              <Tag>{label(material.material_type)}</Tag>
              <Tag>{label(material.relation_kind)}</Tag>
            </Space>
          ),
        },
        {
          title: "覆盖",
          width: 110,
          render: (_: unknown, material: ClassifiedMaterialNode) => (
            <span>
              {material.member_count} 份材料
              <div className="muted">
                {material.file_count} 文件 · {material.fact_count} 事实
              </div>
            </span>
          ),
        },
      ]}
      locale={{ emptyText: "没有可直接归入的材料节点" }}
    />
  );
}

/** Read-only inventory view: every checklist item gets candidate nodes, while
 * certificates/quotes not tied to a required item stay in honest buckets. */
export default function MaterialClassification() {
  const w = useWorkspace();
  const pid = w.project.project_id;
  const [data, setData] = useState<MaterialClassificationPreview>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error>();

  const load = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError(undefined);
      try {
        const result = await get<MaterialClassificationPreview>(
          `/projects/${encodeURIComponent(pid)}/material-classification`,
          signal,
        );
        if (!signal?.aborted) setData(result);
      } catch (e) {
        if (!signal?.aborted) setError(e as Error);
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [pid],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load, w.project.input_revision]);

  if (loading && !data)
    return (
      <Card className="section-gap">
        <Spin tip="读取材料归类预览">
          <div style={{ minHeight: 120 }} />
        </Spin>
      </Card>
    );
  if (error)
    return (
      <>
        <div className="page-heading">
          <div>
            <Typography.Title level={3}>材料归类（原型）</Typography.Title>
            <p>按核验清单项查看当前材料节点与缺口</p>
          </div>
        </div>
        <Alert
          type="error"
          showIcon
          message="材料归类预览读取失败"
          description={
            <div>
              {error.message}
              <div className="muted" style={{ marginTop: 6 }}>
                若后端刚升级，请重启 API 服务后重试；本页不写数据库。
              </div>
            </div>
          }
          action={<Button onClick={() => void load()}>重新读取</Button>}
        />
      </>
    );
  if (!data)
    return (
      <Card className="section-gap">
        <Empty description="暂无可显示的材料归类" />
      </Card>
    );

  const columns = [
    {
      title: "清单项",
      width: 270,
      render: (_: unknown, item: ChecklistItemCoverage) => (
        <>
          <strong>
            {item.item_no} {item.title}
          </strong>
          <div>
            <Tag>{label(item.stage)}</Tag>
            <Status value={item.status} />
          </div>
          <small className="muted">
            证明材料：{item.evidence_required.join("；") || "待确认"}
          </small>
        </>
      ),
    },
    {
      title: "归类状态",
      width: 150,
      render: (_: unknown, item: ChecklistItemCoverage) => (
        <>
          <Tag color={coverageColor[item.coverage_state]}>
            {coverageText[item.coverage_state]}
          </Tag>
          <div className="muted">{item.materials.length} 个节点</div>
        </>
      ),
    },
    {
      title: "关联材料（候选）",
      width: 295,
      render: (_: unknown, item: ChecklistItemCoverage) => {
        if (item.materials.length === 0) return <span className="muted">—</span>;
        return (
          <>
            {item.materials.slice(0, 2).map((material) => (
              <div key={material.material_id}>{material.title}</div>
            ))}
            {item.materials.length > 2 && (
              <div className="muted">
                另有 {item.materials.length - 2} 个节点
              </div>
            )}
            <div className="muted">展开查看类型、文件数与事实数</div>
          </>
        );
      },
    },
    {
      title: "缺口 / 说明",
      render: (_: unknown, item: ChecklistItemCoverage) => (
        <span>{item.note}</span>
      ),
    },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={3}>材料归类（原型）</Typography.Title>
          <p>
            清单项 → 候选材料节点；业绩包按项目实例展示，未绑定项单独归类
          </p>
        </div>
        <Button onClick={() => void load()} loading={loading}>
          重新读取
        </Button>
      </div>

      <Alert
        className="section-gap"
        type="info"
        showIcon
        message="这是归类，不是核验结论"
        description="“已关联”只表示当前材料看起来对应这个清单项；是否满足要求仍需核验。一个混合组可以同时关联多个清单项；“无直接材料”也可能是未上传或提取遗漏，不等于已确认缺失。"
      />

      <Row gutter={16} className="section-gap">
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="清单项" value={data.summary.items} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="已关联" value={data.summary.linked_items} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic
              title="无直接材料"
              value={data.summary.missing_items}
              valueStyle={
                data.summary.missing_items > 0
                  ? { color: "#ad6800" }
                  : undefined
              }
            />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic
              title="不适用"
              value={data.summary.not_applicable_items}
            />
          </Card>
        </Col>
      </Row>

      <Alert
        className="section-gap"
        type="info"
        showIcon
        message={`${data.summary.current_materials} 个当前材料 → ${data.summary.represented_nodes} 个归类节点`}
        description={`已关联 ${data.summary.linked_nodes} 个节点，其他桶 ${data.summary.other_nodes} 个，未归类 ${data.summary.unclassified_nodes} 个。包组按一个节点显示，成员页数计入“覆盖”，不重复列为独立节点。`}
      />

      <Card size="small" title="按核验清单项归类" className="section-gap">
        <Table
          rowKey="checklist_item_key"
          size="small"
          pagination={false}
          dataSource={data.items}
          columns={columns}
          expandable={{
            rowExpandable: (item: ChecklistItemCoverage) =>
              item.materials.length > 0,
            expandedRowRender: (item: ChecklistItemCoverage) => (
              <MaterialNodes materials={item.materials} />
            ),
          }}
          locale={{ emptyText: "后端尚未发布核验清单项" }}
        />
      </Card>

      {data.other_buckets.map((bucket: MaterialBucket) => (
        <Card
          key={bucket.bucket_key}
          size="small"
          className="section-gap"
          title={
            <Space wrap>
              <span>{bucket.title}</span>
              <Tag>{bucket.materials.length} 个节点</Tag>
            </Space>
          }
        >
          <Alert
            className="section-gap"
            type="info"
            showIcon
            message="这些材料不绑定清单项"
            description={bucket.note}
          />
          <MaterialNodes materials={bucket.materials} />
        </Card>
      ))}

      {data.unclassified_material_ids.length > 0 && (
        <Alert
          className="section-gap"
          type="warning"
          showIcon
          message={`${data.unclassified_material_ids.length} 个材料节点未归类`}
          description={data.unclassified_material_ids.join("；")}
        />
      )}

      <Details value={data} title="查看材料归类原始 JSON（只读）" />
    </>
  );
}
