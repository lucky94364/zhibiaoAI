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
  EvidenceManifestPreview,
  ResolvedManifestInstance,
  ResolvedManifestMaterial,
} from "../../api/types";
import { Details, label, Status, useWorkspace } from "./shared";

const roleText: Record<string, string> = {
  contract: "合同文档",
  invoice: "发票",
  acceptance: "验收报告",
  announcement: "中标/成交公告",
  certificate: "证书",
  query: "查询结果",
  supporting: "辅助材料",
  other: "其他材料",
};
const roleLabel = (value: string) => roleText[value] || label(value);

/** Read-only c02 manifest preview. It explains the proposed hierarchy and
 * highlights missing roles; it is not an eligibility or scoring decision. */
export default function EvidenceManifest() {
  const w = useWorkspace();
  const pid = w.project.project_id;
  const [data, setData] = useState<EvidenceManifestPreview>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error>();

  const load = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError(undefined);
      try {
        const result = await get<EvidenceManifestPreview>(
          `/projects/${encodeURIComponent(pid)}/evidence-manifest/c02`,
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
        <Spin tip="读取 c02 证据清单预览">
          <div style={{ minHeight: 120 }} />
        </Spin>
      </Card>
    );
  if (error)
    return (
      <>
        <div className="page-heading">
          <div>
            <Typography.Title level={3}>证据清单（原型）</Typography.Title>
            <p>c02 近三年同类业绩 · 只读 JSON 层级预览</p>
          </div>
        </div>
        <Alert
          type="error"
          showIcon
          message="证据清单预览读取失败"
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
        <Empty description="暂无可显示的 c02 证据清单" />
      </Card>
    );

  const quantity = data.manifest.quantity;
  const scoreText =
    quantity.score_each != null && quantity.score_max != null
      ? `每个 ${quantity.score_each} 分，最高 ${quantity.score_max} 分`
      : "分值见清单原文";
  const issues = data.issues || [];
  const columns = [
    {
      title: "材料角色",
      width: 155,
      render: (_: unknown, material: ResolvedManifestMaterial) => (
        <>
          <strong>{roleLabel(material.role)}</strong>
          <div>
            {material.required ? (
              <Tag color="blue">必需</Tag>
            ) : (
              <Tag>可选</Tag>
            )}
          </div>
        </>
      ),
    },
    {
      title: "材料 / 文件",
      width: 330,
      render: (_: unknown, material: ResolvedManifestMaterial) => (
        <>
          <div>
            {material.titles.slice(0, 2).join("；") ||
              material.material_ids.join("；")}
            {material.titles.length > 2
              ? ` 等 ${material.titles.length} 份`
              : ""}
          </div>
          <small className="muted">
            {material.material_ids.length} 个材料 ·{" "}
            {material.file_ids.length} 个文件 · {material.fact_count} 条事实
          </small>
        </>
      ),
    },
    {
      title: "类型 / 状态",
      width: 190,
      render: (_: unknown, material: ResolvedManifestMaterial) => (
        <Space wrap>
          {[...new Set(material.material_types)].map((type) => (
            <Tag key={`${material.role}-${type}`}>{label(type)}</Tag>
          ))}
          <Status value={material.extraction_state} />
        </Space>
      ),
    },
    {
      title: "展开查看",
      width: 110,
      render: (_: unknown, material: ResolvedManifestMaterial) => (
        <span className="muted">
          {material.material_ids.length > 1 || material.titles.length > 1
            ? "材料与文件明细"
            : "单份材料"}
        </span>
      ),
    },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={3}>证据清单（原型）</Typography.Title>
          <p>
            c02 近三年同类业绩 · 清单项 → 项目实例 → 材料节点 → 文件/事实
          </p>
        </div>
        <Space>
          <Button onClick={() => void load()} loading={loading}>
            重新读取
          </Button>
        </Space>
      </div>

      <Alert
        className="section-gap"
        type={data.valid ? "info" : "error"}
        showIcon
        message={
          data.valid
            ? "manifest 结构校验通过，但这不是资格或评分结论"
            : "manifest 结构校验未通过，请先核对引用"
        }
        description={
          <div>
            由当前材料实时生成，只读、不写库、不递增输入版本、不运行 WF03。
            输入版本 {w.project.input_revision}；合同多页在本页合并为一个合同文档节点，
            发票/验收报告/公告各自独立。数量提示 {quantity.min}–{quantity.max} 个，
            {scoreText}；验收报告只影响每项满分（1→2 分），不影响合同业绩成立，
            也不是资格门槛。
          </div>
        }
      />

      <Row gutter={16} className="section-gap">
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="项目实例" value={data.summary.instances} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="引用材料" value={data.summary.materials} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic
              title="按原文预计得分"
              value={
                data.summary.score_points == null
                  ? "-"
                  : `${data.summary.score_points}`
              }
              suffix={
                data.summary.score_max == null
                  ? ""
                  : `/ ${data.summary.score_max}`
              }
              valueStyle={
                data.summary.score_points != null &&
                data.summary.score_max != null &&
                data.summary.score_points < data.summary.score_max
                  ? { color: "#ad6800" }
                  : undefined
              }
            />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic
              title="缺合同实例"
              value={data.summary.missing_required_roles}
              valueStyle={
                data.summary.missing_required_roles > 0
                  ? { color: "#ad6800" }
                  : undefined
              }
            />
          </Card>
        </Col>
      </Row>

      {data.manifest.notes.length > 0 && (
        <Alert
          className="section-gap"
          type="info"
          showIcon
          message="清单口径"
          description={data.manifest.notes.join("；")}
        />
      )}

      {issues.length > 0 && (
        <Card size="small" title="校验提示" className="section-gap">
          <Space direction="vertical" style={{ width: "100%" }}>
            {issues.map((issue, index) => (
              <Alert
                key={`${issue.code}-${issue.path || index}`}
                type={issue.severity === "error" ? "error" : "warning"}
                showIcon
                message={`${issue.code} · ${issue.severity === "error" ? "错误" : "提示"}`}
                description={issue.message}
              />
            ))}
          </Space>
        </Card>
      )}

      {data.instances.map((instance: ResolvedManifestInstance) => {
        const missing = instance.missing_required_roles || [];
        return (
          <Card
            key={instance.instance_key}
            className="section-gap"
            title={
              <Space wrap>
                <span>{instance.title}</span>
                <Tag>{instance.instance_key}</Tag>
              </Space>
            }
            extra={
              <Space wrap>
                {instance.score_state === "full" ? (
                  <Tag color="green">按原文每项 2 分</Tag>
                ) : instance.score_state === "partial" ? (
                  <Tag color="gold">按原文每项 1 分</Tag>
                ) : (
                  <Tag>未计分</Tag>
                )}
                {missing.length > 0 && (
                  <Tag color="red">缺合同</Tag>
                )}
              </Space>
            }
          >
            {instance.score_state === "partial" && (
              <Alert
                className="section-gap"
                type="info"
                showIcon
                message="评分说明：只有合同，按原文每项得 1 分"
                description="合同业绩已经成立；验收报告只影响每项从 1 分提高到 2 分，不影响这项业绩是否存在，也不是资格门槛。"
              />
            )}
            {missing.length > 0 && (
              <Alert
                className="section-gap"
                type="warning"
                showIcon
                message={`缺合同：${missing.map(roleLabel).join("、")}`}
                description="当前项目实例没有可识别的合同材料，无法证明该项目业绩；需人工核对，不等于资格失败。"
              />
            )}
            <Table
              rowKey={(material) =>
                `${instance.instance_key}-${material.role}-${material.material_ids.join(",")}`
              }
              size="small"
              pagination={false}
              dataSource={instance.materials}
              columns={columns}
              expandable={{
                expandedRowRender: (material: ResolvedManifestMaterial) => (
                  <div>
                    <b>材料 ID</b>
                    <ul>
                      {material.material_ids.map((id) => (
                        <li key={id}>
                          <code>{id}</code>
                        </li>
                      ))}
                    </ul>
                    <b>文件 ID</b>
                    <ul>
                      {material.file_ids.map((id) => (
                        <li key={id}>
                          <code>{id}</code>
                        </li>
                      ))}
                    </ul>
                    {material.titles.length > 0 && (
                      <>
                        <b>材料标题</b>
                        <ul>
                          {material.titles.map((title, index) => (
                            <li key={`${title}-${index}`}>{title}</li>
                          ))}
                        </ul>
                      </>
                    )}
                  </div>
                ),
              }}
            />
          </Card>
        );
      })}

      <Card size="small" className="section-gap" title="范围说明">
        <p style={{ margin: 0 }}>
          本页只展示 c02（近三年同类业绩）。另有{" "}
          {data.unreferenced_current_material_ids.length}{" "}
          个当前材料未直接引用，属于其他资格、人员或信用要求；这不是材料缺失，
          也不代表它们已经满足对应要求。
        </p>
      </Card>

      <Details value={data} title="查看 manifest 原始 JSON（只读）" />
    </>
  );
}
