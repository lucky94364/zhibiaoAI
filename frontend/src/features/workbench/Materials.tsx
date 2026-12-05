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
} from "antd";
import { intentKey, write } from "../../api/client";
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
    [layoutFile, setLayoutFile] = useState<File>();
  const [form] = Form.useForm(),
    [groupForm] = Form.useForm();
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
        <Button
          disabled={w.busy || !fileIds.length || w.activity.jobs.some(j => j.kind === "extract_requirements" && ["queued","running"].includes(j.state))}
          onClick={() =>
            void w.mutate(
              mutation(
                `/projects/${w.project.project_id}/${kind === "tender" ? "requirement" : "material"}-extractions`,
                {
                  file_ids: fileIds,
                  ...(kind === "tender" ? {strategy:"semantic_v2"} : {}),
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
            <p key={id}>
              {m?.title} · {m?.entity_name || "未知主体"} · {id}
            </p>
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
