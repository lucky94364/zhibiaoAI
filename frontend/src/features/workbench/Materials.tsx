import { useState } from "react";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Drawer,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tabs,
  Typography,
  message,
} from "antd";
import { get, intentKey, write } from "../../api/client";
import type { Bag, FileRecord, Material } from "../../api/types";
import Source from "./Source";
import FileTree from "./FileTree";
import {
  Details,
  label,
  mutation,
  References,
  Status,
  useWorkspace,
  words,
} from "./shared";
export const materialTypes = [
  "business_license",
  "qualification_certificate",
  "personnel_certificate",
  "financial_report",
  "performance_contract",
  "product_document",
  "bank_credit_proof",
  "tax_payment_proof",
  "social_security_proof",
  "credit_query",
  "performance_acceptance",
  "invoice",
  "commitment",
  "commercial_response",
  "performance_package",
  "award_notice",
  "id_card",
  "unknown",
];
const options = materialTypes.map((value) => ({ value, label: words[value] }));
export default function Materials() {
  const w = useWorkspace(), canConvert = w.capabilities.word_converter === "available",
    [fileIds, setFileIds] = useState<React.Key[]>([]),
    [mids, setMids] = useState<React.Key[]>([]),
    [kind, setKind] = useState<"tender" | "material">("tender"),
    [viewFile, setViewFile] = useState<FileRecord>(),
    [selected, setSelected] = useState<Material>(),
    [mode, setMode] = useState<"classification" | "corrections">(),
    [group, setGroup] = useState(false),
    [history, setHistory] = useState(false),
    [tag, setTag] = useState("all"),
    [relation, setRelation] = useState("same_document"),
    [editRevision, setEditRevision] = useState(w.project.input_revision),
    [layoutFile, setLayoutFile] = useState<File>(),
    [packageMode, setPackageMode] = useState(false),
    [packageTitle, setPackageTitle] = useState(""),
    [confirmRows, setConfirmRows] = useState<
      {
        fact_id: string;
        source_block_id: string;
        text: string;
        normalized: string;
        checked: boolean;
      }[]
    >([]),
    [acceptQuestions, setAcceptQuestions] = useState(false),
    [ignoredSuggestions, setIgnoredSuggestions] = useState<string[]>([]),
    [profile, setProfile] = useState<Bag>(),
    [memberRoles, setMemberRoles] = useState<Record<string, string>>({}),
    [profileLoading, setProfileLoading] = useState(false);
  const [form] = Form.useForm(),
    [groupForm] = Form.useForm(),
    [confirmForm] = Form.useForm();
  const latestExtraction = [...w.activity.jobs]
    .reverse()
    .find(
      (j) =>
        j.kind === "extract_materials" &&
        j.state === "succeeded" &&
        Array.isArray(j.output?.group_suggestions),
    );
  const pageProfile = profile || latestExtraction?.output?.page_profile;
  const suggestions = (latestExtraction?.output?.group_suggestions || []).filter(
    (s: Bag) =>
      !ignoredSuggestions.includes(String(s.reason)) &&
      (s.member_material_ids || []).length >= 2,
  );
  const catalog = w.materials.filter(
    (m) =>
      (history || m.artifact_state === "current") &&
      (tag === "all" || m.labels.includes(tag) || m.material_type === tag),
  );
  async function upload(list: FileList | null) {
    if (!list) return;
    const files = Array.from(list);
    // A companion PDF is only unambiguous for a single Word upload.  Batch
    // uploads keep the fallback text instead of guessing which PDF belongs to
    // which Word file.
    const companion = files.length === 1 && /\.docx?$/i.test(files[0].name) ? layoutFile : undefined;
    const requests = files.map((file) => {
      const body = new FormData();
      body.set("file", file);
      body.set("source_kind", kind);
      body.set("relative_path", file.webkitRelativePath || "");
      if (companion) body.set("layout_file", companion);
      const key = intentKey();
      return () => write(`/projects/${w.project.project_id}/files`, body, key);
    });
    await w.mutate(async () => {
      for (const request of requests) await request();
      return true;
    });
    setLayoutFile(undefined);
  }
  const files = (
    <>
      <div className="toolbar">
        <Select
          aria-label="上传文件用途"
          value={kind}
          onChange={(value) => {
            setKind(value);
            setFileIds([]);
          }}
          options={[
            { value: "tender", label: "招标文件" },
            { value: "material", label: "材料文件" },
          ]}
        />
        <label className="upload-button">
          上传文件
          <input
            aria-label="上传文件"
            disabled={w.busy}
            type="file"
            multiple
            accept=".pdf,.png,.jpg,.jpeg,.doc,.docx"
            onChange={(e) => {
              void upload(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
        <label className="upload-button secondary">
          {layoutFile ? `配套 PDF：${layoutFile.name}` : canConvert ? "配套冻结 PDF（单个 Word 可选，不选则自动转换）" : "配套冻结 PDF（单个 Word 可选）"}
          <input
            aria-label="配套冻结 PDF（单个 Word 可选）"
            disabled={w.busy}
            type="file"
            accept=".pdf"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              setLayoutFile(file);
            }}
          />
        </label>
        <label className="upload-button secondary">
          上传目录
          <input
            aria-label="上传目录"
            disabled={w.busy}
            type="file"
            multiple
            {...({ webkitdirectory: "" } as Bag)}
            onChange={(e) => {
              void upload(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
        {kind === "material" && (
          <>
            <Checkbox
              checked={packageMode}
              onChange={(e) => setPackageMode(e.target.checked)}
            >
              按一个材料包提取（同一文档 / 证据集）
            </Checkbox>
            {packageMode && (
              <Input
                aria-label="材料包标题"
                placeholder="材料包标题，例如：某项目合同+发票+验收"
                value={packageTitle}
                onChange={(e) => setPackageTitle(e.target.value)}
                style={{ width: 280 }}
              />
            )}
          </>
        )}
        <Button
          disabled={w.busy || !fileIds.length || w.activity.jobs.some(j => j.kind === "extract_requirements" && ["queued","running"].includes(j.state))}
          onClick={() =>
            void w.mutate(
              mutation(
                `/projects/${w.project.project_id}/${kind === "tender" ? "requirement" : "material"}-extractions`,
                {
                  file_ids: fileIds,
                  ...(kind === "tender" ? {strategy:"semantic_v2"} : {}),
                  ...(kind === "material" && packageMode
                    ? {
                        package: {
                          title:
                            packageTitle.trim() ||
                            `材料包（${fileIds.length} 份）`,
                          relation_hint: "evidence_set",
                        },
                      }
                    : {}),
                  expected_input_revision: w.project.input_revision,
                },
              ),
            )
          }
        >
          提取所选{kind === "tender" ? "招标要求" : "材料"}
        </Button>
        <Button onClick={() => w.operation()}>补材 / 替换</Button>
      </div>
      <Alert
        type="info"
        message="上传只保存原件；请先解析，再选择相同用途文件提取。Word 未选配套 PDF 时，单个文件会在转换器可用时自动转 PDF；批量上传不会猜测 PDF 归属。pending材料不会立即成为有效证据。"
      />
      <div className="file-browser">
        <aside>
          <h4>原目录</h4>
          <FileTree files={w.files} open={setViewFile} />
        </aside>
        <div className="file-table">
          <Table
            dataSource={w.files}
            rowKey="file_id"
            scroll={{ x: 950 }}
            pagination={{ pageSize: 12 }}
            rowSelection={{
              selectedRowKeys: fileIds,
              onChange: setFileIds,
              getCheckboxProps: (f) => ({
                disabled:
                  f.source_kind !== kind ||
                  !!f.supplement_operation_id ||
                  f.active_state === "superseded" ||
                  f.parse_state !== "succeeded",
              }),
            }}
            columns={[
              {
                title: "原目录 / 文件",
                width: 310,
                render: (_, f) => (
                  <>
                    <strong>{f.relative_path || f.original_name}</strong>
                    <div className="muted">{f.file_id}</div>
                    <span>
                      v{f.version_no} ·{" "}
                      {f.source_kind === "tender" ? "招标" : "材料"} ·{" "}
                      {f.page_count ?? "?"}页
                    </span>
                    {f.replaces_file_id && (
                      <div>替换自 {f.replaces_file_id}</div>
                    )}
                  </>
                ),
              },
              {
                title: "有效 / 解析状态",
                render: (_, f) => (
                  <>
                    <Status value={f.active_state} />
                    <Status value={f.parse_state} />
                    {f.error && <p className="error-text">{f.error.message}</p>}
                  </>
                ),
              },
              {
                title: "所属补材操作",
                render: (_, f) =>
                  f.supplement_operation_id ? (
                    <Button
                      type="link"
                      onClick={() => w.operation(f.supplement_operation_id!)}
                    >
                      {f.supplement_operation_id}
                    </Button>
                  ) : (
                    "普通上传"
                  ),
              },
              {
                title: "操作",
                render: (_, f) => (
                  <Space wrap>
                    <Button size="small" onClick={() => setViewFile(f)}>
                      原文与页面
                    </Button>
                    <Button
                      size="small"
                      disabled={
                        w.busy ||
                        !!f.supplement_operation_id ||
                        f.active_state === "superseded" ||
                        f.parse_state === "processing"
                      }
                      onClick={() =>
                        void w.mutate(mutation(`/files/${f.file_id}/parse`, {}))
                      }
                    >
                      {f.parse_state === "succeeded" ? "重新解析" : "解析"}
                    </Button>
                  </Space>
                ),
              },
            ]}
            locale={{ emptyText: "尚无文件" }}
          />
        </div>
      </div>
    </>
  );
  const materials = (
    <>
      <Space wrap className="section-gap">
        <Select
          aria-label="材料标签筛选"
          value={tag}
          onChange={setTag}
          options={[{ value: "all", label: "全部材料 / 混放" }, ...options]}
          style={{ width: 210 }}
        />
        <Checkbox
          checked={history}
          onChange={(e) => setHistory(e.target.checked)}
        >
          包含历史 / 暂存
        </Checkbox>
        <Button
          disabled={w.busy || mids.length < 2}
          onClick={() => {
            setGroup(true);
            setEditRevision(w.project.input_revision);
            groupForm.resetFields();
            setMemberRoles({});
            setRelation("same_document");
          }}
        >
          归组所选材料（{mids.length}）
        </Button>
      </Space>
      <Alert
        type="warning"
        message="分类、标签和归组只表达组织关系，不认证真实性或可用性。待复核材料继续保持待复核。"
      />
      {suggestions.length > 0 && (
        <Card size="small" className="section-gap" title="AI 归组建议（必须人工确认）">
          <Alert
            type="info"
            showIcon
            message="建议来自当前 WF02 的页面/资产引用，不自动建组，也不把截图数量当业绩数量。"
          />
          {suggestions.map((s: Bag, index: number) => (
            <div className="source-block" key={`${s.reason}-${index}`}>
              <strong>{label(s.relation_kind)}</strong>
              <p>{s.reason}</p>
              <Space wrap>
                {(s.member_material_ids || []).map((id: string) => (
                  <span key={id}>
                    {w.materials.find((m) => m.material_id === id)?.title || id}
                  </span>
                ))}
              </Space>
              <Space wrap className="section-gap">
                <Button
                  size="small"
                  type="primary"
                  onClick={() => {
                    const members = (s.member_material_ids || []).filter(
                      (id: string) =>
                        w.materials.some(
                          (m) =>
                            m.material_id === id &&
                            m.artifact_state === "current",
                        ),
                    );
                    if (members.length < 2) return;
                    setMids(members);
                    setGroup(true);
                    setEditRevision(w.project.input_revision);
                    setMemberRoles({});
                    setRelation(
                      s.relation_kind === "duplicate_views"
                        ? "duplicate_views"
                        : s.relation_kind,
                    );
                    groupForm.setFieldsValue({
                      title: `AI建议：${s.relation_kind}`,
                      material_type: "performance_package",
                      relation_kind: s.relation_kind,
                      reason: s.reason,
                    });
                  }}
                >
                  采用建议并核对
                </Button>
                <Button
                  size="small"
                  onClick={() =>
                    setIgnoredSuggestions((old) => [
                      ...old,
                      String(s.reason),
                    ])
                  }
                >
                  忽略
                </Button>
              </Space>
            </div>
          ))}
        </Card>
      )}
      <Card
        size="small"
        className="section-gap"
        title="页级画像 / 疑似水印 / 缺页与重复提示"
        extra={
          <Button
            size="small"
            loading={profileLoading}
            disabled={w.busy}
            onClick={async () => {
              setProfileLoading(true);
              try {
                setProfile(
                  await get<Bag>(
                    `/projects/${w.project.project_id}/material-profile`,
                  ),
                );
              } finally {
                setProfileLoading(false);
              }
            }}
          >
            重新读取
          </Button>
        }
      >
        <Alert
          type="info"
          showIcon
          message="只读画像：水印字样、缺页和重复均是提示，不修改材料，也不作为事实或删除依据。"
        />
        {!pageProfile ? (
          <p className="muted">
            尚无画像。完成材料提取后自动生成，也可点击“重新读取”。
          </p>
        ) : pageProfile.error ? (
          <Alert type="warning" message={`画像生成失败：${pageProfile.error}`} />
        ) : (
          <>
            <p>
              {(pageProfile.files || []).length} 份文件 ·{" "}
              {(pageProfile.group_candidates || []).length} 条分组提示 ·{" "}
              {(pageProfile.duplicate_candidates || []).length} 条重复提示 ·{" "}
              {(pageProfile.continuity || []).filter((c: Bag) => c.question)
                .length}{" "}
              份存在页码疑问
            </p>
            {pageProfile.quality_summary && (
              <p className="muted">
                {pageProfile.quality_summary.pages} 页 · 低文字{" "}
                {pageProfile.quality_summary.low_text_pages} 页 · 缺图{" "}
                {pageProfile.quality_summary.missing_image_pages} 页 · 疑似水印{" "}
                {pageProfile.quality_summary.watermark_suspected_pages} 页
              </p>
            )}
            {(pageProfile.group_candidates || []).map((g: Bag, i: number) => (
              <div key={`group-${i}`} className="source-block">
                <strong>分组提示：{label(g.relation_hint)}（需人工建组）</strong>
                <p>{g.reason}</p>
                <small>
                  {(g.members || [])
                    .map(
                      (m: Bag) =>
                        `${m.original_name} 第${m.page_index}页${
                          m.printed_page_no ? `（印刷页码 ${m.printed_page_no}）` : ""
                        }`,
                    )
                    .join(" · ")}
                </small>
              </div>
            ))}
            {(pageProfile.continuity || [])
              .filter((c: Bag) => c.question)
              .map((c: Bag, i: number) => (
                <Alert
                  key={`${c.file_id}-${i}`}
                  type="warning"
                  message={c.question}
                  description={`文件 ${c.file_id} · 缺页 ${(c.missing || []).join("、") || "无"}`}
                />
              ))}
            {(pageProfile.duplicate_candidates || []).map(
              (d: Bag, i: number) => (
                <div key={i} className="source-block">
                  <strong>重复提示</strong>
                  <p>{d.reason}</p>
                  <small>
                    {d.left?.file_id} 第{d.left?.page_index}页 ↔{" "}
                    {d.right?.file_id} 第{d.right?.page_index}页
                    {d.text_similarity != null
                      ? ` · 文字相似度 ${d.text_similarity}`
                      : ""}
                  </small>
                </div>
              ),
            )}
            {(pageProfile.files || []).map((f: Bag) => (
              <details key={f.file_id} className="json-detail">
                <summary>
                  {f.original_name} · {f.page_count ?? "?"}页 ·{" "}
                  {(f.pages || []).filter((p: Bag) => p.watermark_suspected)
                    .length}{" "}
                  页疑似水印
                </summary>
                <Table
                  size="small"
                  pagination={false}
                  rowKey={(p: Bag) => `${p.file_id}-${p.page_index}`}
                  dataSource={f.pages || []}
                  columns={[
                    { title: "物理页", dataIndex: "page_index" },
                    { title: "印刷页码", dataIndex: "printed_page_no" },
                    {
                      title: "类别提示",
                      dataIndex: "likely_doc_type",
                      render: (v) => (v ? label(v) : "未判断"),
                    },
                    {
                      title: "疑似水印",
                      dataIndex: "watermark_hints",
                      render: (v: string[]) =>
                        (v || []).join("、") || "未检测到字样",
                    },
                    {
                      title: "质量",
                      render: (_, p: Bag) => (
                        <Space>
                          {p.low_text && <Status value="partial" />}
                          {p.image_state !== "ready" && (
                            <Status value="needs_review" />
                          )}
                        </Space>
                      ),
                    },
                  ]}
                />
              </details>
            ))}
          </>
        )}
      </Card>
      <Table
        rowKey="material_id"
        dataSource={catalog}
        rowSelection={{
          selectedRowKeys: mids,
          onChange: setMids,
          getCheckboxProps: (m) => ({
            disabled: m.artifact_state !== "current",
          }),
        }}
        pagination={{ pageSize: 12 }}
        columns={[
          {
            title: "材料 / 标签",
            render: (_, m) => (
              <>
                <Button type="link" onClick={() => setSelected(m)}>
                  {m.title}
                </Button>
                <div>
                  {m.labels.map((v) => (
                    <Status key={v} value={v} />
                  ))}
                </div>
                <small>{m.material_id}</small>
              </>
            ),
          },
          {
            title: "主体 / 人员",
            render: (_, m) => (
              <>
                {m.entity_name || "主体未知"}
                <br />
                {m.person_name}
              </>
            ),
          },
          {
            title: "版本 / 提取",
            render: (_, m) => (
              <>
                <Status value={m.artifact_state} />
                <Status value={m.extraction_state} />
                <Status
                  value={
                    m.provenance.call?.is_simulated
                      ? "模拟AI材料"
                      : m.provenance.call?.provider ||
                        m.provenance.origin_kind ||
                        "来源待核对"
                  }
                />
                <Status value={m.relation_kind} />
              </>
            ),
          },
          {
            title: "文件说明",
            render: (_, m) => (
              <Typography.Paragraph
                ellipsis={{ rows: 2 }}
                style={{ marginBottom: 0, maxWidth: 320 }}
              >
                {m.provenance.description || "未生成文件说明"}
              </Typography.Paragraph>
            ),
          },
          {
            title: "疑问",
            render: (_, m) => m.questions.join("；") || "未记录疑问",
          },
          {
            title: "来源文件",
            render: (_, m) => (
              <Space direction="vertical">
                {m.file_ids.map((fid) => (
                  <Button
                    size="small"
                    key={fid}
                    onClick={() =>
                      setViewFile(w.files.find((f) => f.file_id === fid))
                    }
                  >
                    {w.files.find((f) => f.file_id === fid)?.original_name ||
                      fid}
                  </Button>
                ))}
              </Space>
            ),
          },
        ]}
        expandable={{
          expandedRowRender: (m) => (
            <Details
              value={{
                members: m.group_members,
                canonical: m.canonical_member_id,
                coverage: m.provenance.coverage,
                questions: m.questions,
              }}
              title="归组 / canonical / 覆盖"
            />
          ),
        }}
      />
    </>
  );
  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={3}>文件与材料</Typography.Title>
          <p>保留原目录、文件版本、识别来源与处理缺口。</p>
        </div>
        <span>
          {w.files.length} 份原件 ·{" "}
          {w.materials.filter((m) => m.artifact_state === "current").length}{" "}
          项当前目录
        </span>
      </div>
      <Card>
        <Tabs
          items={[
            { key: "files", label: "原目录与上传", children: files },
            { key: "materials", label: "材料 / 标签视图", children: materials },
          ]}
        />
      </Card>
      {viewFile && (
        <Source
          pid={w.project.project_id}
          file={viewFile}
          close={() => setViewFile(undefined)}
        />
      )}
      <Drawer
        title="材料字段与来源"
        width={760}
        open={!!selected}
        onClose={() => {
          setSelected(undefined);
          setMode(undefined);
        }}
      >
        {w.notice}
        {selected && (
          <>
            <Typography.Title level={4}>{selected.title}</Typography.Title>
            <Typography.Paragraph>
              {selected.provenance.description || "未生成文件说明"}
            </Typography.Paragraph>
            <Status value={selected.extraction_state} />
            <Status
              value={
                selected.provenance.call?.is_simulated
                  ? "模拟AI材料"
                  : selected.provenance.call?.provider ||
                    selected.provenance.origin_kind ||
                    "来源待核对"
              }
            />
            <Status value={selected.artifact_state} />
            <p>{selected.questions.join("；")}</p>
            <Space>
              <Button
                disabled={w.busy || selected.artifact_state !== "current"}
                onClick={() => {
                  setMode("classification");
                  setEditRevision(w.project.input_revision);
                  form.setFieldsValue({
                    material_type: selected.material_type,
                    labels: selected.labels,
                    reason: "",
                  });
                }}
              >
                订正分类 / 标签
              </Button>
              <Button
                disabled={
                  w.busy ||
                  selected.artifact_state !== "current" ||
                  !selected.facts.length
                }
                onClick={() => {
                  setMode("corrections");
                  setEditRevision(w.project.input_revision);
                  form.resetFields();
                }}
              >
                人工字段订正
              </Button>
              <Button
                disabled={
                  w.busy ||
                  selected.artifact_state !== "current" ||
                  !selected.facts.some((f) => f.source_refs?.length)
                }
                onClick={() => {
                  setConfirmRows(
                    selected.facts
                      .filter((f) => f.source_refs?.length)
                      .map((f) => ({
                        fact_id: f.fact_id,
                        source_block_id: f.source_refs[0].block_id,
                        text: String(
                          f.raw_value ?? f.source_refs[0].quote ?? "",
                        ),
                        normalized: JSON.stringify(
                          f.normalized_value ?? f.raw_value ?? "",
                        ),
                        checked: true,
                      })),
                  );
                  setAcceptQuestions(false);
                  confirmForm.resetFields();
                }}
              >
                逐字段看图确认
              </Button>
            </Space>
            {selected.facts.map((f) => (
              <div className="source-block" key={f.fact_id}>
                <strong>{f.field_key}</strong>
                <p>
                  原始值：{String(f.raw_value ?? "未知")}
                  <br />
                  规范值：{JSON.stringify(f.normalized_value)} {f.unit}
                </p>
                <Status value={f.extraction_state} />
                <References refs={f.source_refs} open={w.source} />
                <Details value={f} title="字段、原文与来源方法" />
              </div>
            ))}
            {selected.material_type === "credit_query" && (
              <Card
                className="section-gap"
                size="small"
                title="信用查询逐项核对（空白/未加载 ≠ 无记录）"
              >
                <Table
                  size="small"
                  pagination={false}
                  rowKey={(f: Bag) => String(f.fact_id)}
                  dataSource={selected.facts}
                  columns={[
                    {
                      title: "字段",
                      dataIndex: "field_key",
                      render: (v) => <code>{v}</code>,
                    },
                    {
                      title: "原文 / 规范值",
                      render: (_, f: Bag) => (
                        <>
                          <div>{String(f.raw_value ?? "—")}</div>
                          <small className="muted">
                            {JSON.stringify(f.normalized_value)}
                          </small>
                        </>
                      ),
                    },
                    {
                      title: "状态",
                      dataIndex: "extraction_state",
                      render: (v) => <Status value={v} />,
                    },
                  ]}
                />
                <p className="muted">
                  主体、事项、网站、查询时间、结果五项分别核对；网页空白、验证码/登录阻断或主体被裁切时不得写成“没有记录”。查询日期未显示时保留疑问，不能补造日期。
                </p>
              </Card>
            )}
            {confirmRows.length > 0 && (
              <Card
                className="section-gap"
                title="逐字段看图确认（生成人工来源并递增版本）"
              >
                <Alert
                  type="info"
                  showIcon
                  message="请点开右侧原页逐字段核对；确认只证明你看到了该值，不认证签章、网站或材料真实性。"
                />
                <p>
                  当前材料仍为 <Status value={selected.extraction_state} />
                  。只有全部字段都有人工来源、覆盖完整、非模拟调用且疑问已处理时才会转为可用；否则继续待复核。
                </p>
                {confirmRows.map((row, index) => (
                  <div className="source-block" key={row.fact_id}>
                    <Checkbox
                      checked={row.checked}
                      onChange={(e) =>
                        setConfirmRows((old) =>
                          old.map((item, i) =>
                            i === index
                              ? { ...item, checked: e.target.checked }
                              : item,
                          ),
                        )
                      }
                    >
                      <strong>
                        {
                          selected.facts.find((f) => f.fact_id === row.fact_id)
                            ?.field_key
                        }
                      </strong>
                    </Checkbox>
                    <Input
                      addonBefore="确认原文"
                      value={row.text}
                      onChange={(e) =>
                        setConfirmRows((old) =>
                          old.map((item, i) =>
                            i === index
                              ? { ...item, text: e.target.value }
                              : item,
                          ),
                        )
                      }
                    />
                    <Input
                      addonBefore="规范值 JSON"
                      value={row.normalized}
                      onChange={(e) =>
                        setConfirmRows((old) =>
                          old.map((item, i) =>
                            i === index
                              ? { ...item, normalized: e.target.value }
                              : item,
                          ),
                        )
                      }
                    />
                  </div>
                ))}
                <Form
                  form={confirmForm}
                  layout="vertical"
                  onFinish={async (values) => {
                    const selectedRows = confirmRows.filter((r) => r.checked);
                    if (!selectedRows.length) {
                      message.error("至少选择一个已核对的字段");
                      return;
                    }
                    const confirmations = [];
                    for (const row of selectedRows) {
                      let normalized;
                      try {
                        normalized = JSON.parse(row.normalized);
                      } catch {
                        message.error(
                          `字段 ${row.fact_id} 的规范值不是合法 JSON；文本请加双引号`,
                        );
                        return;
                      }
                      confirmations.push({
                        fact_id: row.fact_id,
                        source_block_id: row.source_block_id,
                        transcription_text: row.text,
                        normalized_value: normalized,
                      });
                    }
                    const result = await w.mutate(
                      mutation(`/materials/${selected.material_id}/confirmations`, {
                        expected_input_revision: editRevision,
                        reason: values.reason,
                        accept_questions: acceptQuestions,
                        confirmations,
                      }),
                    );
                    if (result) {
                      setSelected(result as Material);
                      setConfirmRows([]);
                    }
                  }}
                >
                  <Form.Item
                    label="确认理由 / 核对说明"
                    name="reason"
                    rules={[{ required: true }]}
                  >
                    <Input.TextArea />
                  </Form.Item>
                  <Checkbox
                    checked={acceptQuestions}
                    onChange={(e) => setAcceptQuestions(e.target.checked)}
                  >
                    我已核对并接受当前疑问（仅清除本材料疑问标记，不认证真实性）
                  </Checkbox>
                  <div className="section-gap">
                    <Button htmlType="submit" type="primary" loading={w.busy}>
                      保存人工确认来源
                    </Button>
                  </div>
                </Form>
              </Card>
            )}
            <Details
              value={selected.provenance}
              title="完整覆盖、视觉观察及人工来源"
            />
            {mode && (
              <Card
                className="section-gap"
                title={
                  mode === "classification" ? "分类订正" : "字段誊写与订正"
                }
              >
                <Form
                  form={form}
                  layout="vertical"
                  onFinish={async (values) => {
                    let body: Bag = {
                      expected_input_revision: editRevision,
                      reason: values.reason,
                    };
                    if (mode === "classification")
                      body = {
                        ...body,
                        material_type: values.material_type,
                        labels: values.labels,
                      };
                    else {
                      let normalized;
                      try {
                        normalized = JSON.parse(values.normalized);
                      } catch {
                        form.setFields([
                          {
                            name: "normalized",
                            errors: ["请输入合法JSON；文本加双引号"],
                          },
                        ]);
                        return;
                      }
                      body.corrections = [
                        {
                          fact_id: values.fact_id,
                          source_block_id: values.source_block_id,
                          transcription_text: values.transcription_text,
                          normalized_value: normalized,
                          unit: values.unit || null,
                        },
                      ];
                    }
                    if (
                      await w.mutate(
                        mutation(
                          `/materials/${selected.material_id}/${mode}`,
                          body,
                        ),
                      )
                    ) {
                      setSelected(undefined);
                      setMode(undefined);
                    }
                  }}
                >
                  {mode === "classification" ? (
                    <>
                      <Form.Item
                        label="主类别"
                        name="material_type"
                        rules={[{ required: true }]}
                      >
                        <Select
                          showSearch
                          optionFilterProp="label"
                          options={options}
                        />
                      </Form.Item>
                      <Form.Item
                        label="标签"
                        name="labels"
                        rules={[{ required: true }]}
                      >
                        <Select mode="multiple" options={options} />
                      </Form.Item>
                    </>
                  ) : (
                    <>
                      <Form.Item
                        label="字段"
                        name="fact_id"
                        rules={[{ required: true }]}
                      >
                        <Select
                          onChange={(v) => {
                            const fact = selected.facts.find(
                              (f) => f.fact_id === v,
                            );
                            form.setFieldsValue({
                              source_block_id: fact?.source_refs?.[0]?.block_id,
                              normalized: JSON.stringify(
                                fact?.normalized_value,
                              ),
                              transcription_text: "",
                            });
                          }}
                          options={selected.facts.map((f) => ({
                            value: f.fact_id,
                            label: `${f.field_key} · ${f.fact_id}`,
                          }))}
                        />
                      </Form.Item>
                      <Form.Item
                        label="原文块ID（对照右侧原页）"
                        name="source_block_id"
                        rules={[{ required: true }]}
                      >
                        <Input />
                      </Form.Item>
                      <Form.Item
                        label="人工誊写"
                        name="transcription_text"
                        rules={[{ required: true }]}
                      >
                        <Input.TextArea />
                      </Form.Item>
                      <Form.Item
                        label="规范值（JSON）"
                        name="normalized"
                        rules={[{ required: true }]}
                      >
                        <Input />
                      </Form.Item>
                      <Form.Item label="单位（无则留空）" name="unit">
                        <Input />
                      </Form.Item>
                    </>
                  )}
                  <Form.Item
                    label="修改理由"
                    name="reason"
                    rules={[{ required: true }]}
                  >
                    <Input.TextArea />
                  </Form.Item>
                  <Button htmlType="submit" type="primary" loading={w.busy}>
                    保存新材料版本
                  </Button>
                </Form>
              </Card>
            )}
          </>
        )}
      </Drawer>
      <Modal
        title="人工确认材料关系"
        width={650}
        open={group}
        onCancel={() => setGroup(false)}
        footer={null}
      >
        {w.notice}
        <p>
          请先对照成员原页和主体，未确认关系不应归组。重复视图必须指定
          canonical。
        </p>
        {mids.map((id) => {
          const m = w.materials.find((m) => m.material_id === id);
          return (
            <div key={id} className="source-block">
              <p>
                {m?.title} · {m?.entity_name || "未知主体"} · {id}
              </p>
              <Select
                aria-label={`成员角色 ${id}`}
                allowClear
                placeholder="成员角色（可选）"
                value={memberRoles[String(id)]}
                onChange={(value) =>
                  setMemberRoles((old) => {
                    const next = { ...old };
                    if (value) next[String(id)] = value;
                    else delete next[String(id)];
                    return next;
                  })
                }
                options={[
                  "contract",
                  "acceptance",
                  "invoice",
                  "announcement",
                  "certificate",
                  "query",
                  "supporting",
                  "other",
                ].map((value) => ({ value, label: label(value) }))}
                style={{ width: 220 }}
              />
            </div>
          );
        })}
        <Form
          form={groupForm}
          layout="vertical"
          initialValues={{
            relation_kind: "same_document",
            material_type: "performance_package",
          }}
          onFinish={async (values) => {
            if (
              await w.mutate(
                mutation(`/projects/${w.project.project_id}/material-groups`, {
                  ...values,
                  member_material_ids: mids,
                  member_roles: memberRoles,
                  expected_input_revision: editRevision,
                }),
              )
            ) {
              setGroup(false);
              setMids([]);
            }
          }}
        >
          <Form.Item
            label="材料组标题"
            name="title"
            rules={[{ required: true }]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            label="组类别"
            name="material_type"
            rules={[{ required: true }]}
          >
            <Select showSearch optionFilterProp="label" options={options} />
          </Form.Item>
          <Form.Item
            label="关系"
            name="relation_kind"
            rules={[{ required: true }]}
          >
            <Select
              onChange={(v) => {
                setRelation(v);
                if (v !== "duplicate_views")
                  groupForm.setFieldValue("canonical_member_id", undefined);
              }}
              options={["same_document", "evidence_set", "duplicate_views"].map(
                (v) => ({ value: v, label: label(v) }),
              )}
            />
          </Form.Item>
          {relation === "duplicate_views" && (
            <Form.Item
              label="主视图 canonical"
              name="canonical_member_id"
              rules={[{ required: true }]}
            >
              <Select
                options={mids.map((id) => ({
                  value: id,
                  label: `${w.materials.find((m) => m.material_id === id)?.title || "材料"} · ${id}`,
                }))}
              />
            </Form.Item>
          )}
          <Form.Item
            label="关联理由"
            name="reason"
            rules={[{ required: true }]}
          >
            <Input.TextArea />
          </Form.Item>
          <Button type="primary" loading={w.busy} htmlType="submit">
            确认来源关系
          </Button>
        </Form>
      </Modal>
    </>
  );
}
