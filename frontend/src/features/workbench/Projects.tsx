import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Typography,
} from "antd";
import { Link } from "react-router-dom";
import { TenderStart } from "./TenderIntake";
import { get } from "../../api/client";
import type { Context, Project, Scope } from "../../api/types";
import { mutation, Status, useMutation } from "./shared";
const blankContext: Context = {
  bidder_name: null,
  project_leader: null,
  deadline: null,
  timezone: "Asia/Shanghai",
  consortium_members: [],
};
const blankScope: Scope = {
  label: "供应商与商务要求",
  source_clause_labels: [],
  section_titles: [],
  requirement_domains: ["supplier", "commercial"],
  selection_mode: "human_selected",
};
/** Whole context/scope is sent with the displayed revision. No inferred date,
 * dropped consortium member or hidden scope edit during a name-only change. */
export function ProjectForm({
  project,
  close,
  refresh,
}: {
  project?: Project;
  close: () => void;
  refresh: () => Promise<void>;
}) {
  const [form] = Form.useForm();
  const action = useMutation(refresh);
  return (
    <>
      <div className="notice">
        项目版本 {project?.input_revision ?? "新建"} ·
        修改上下文或范围会影响已有核验。主体、负责人和时间都可留空；日期不会限制操作。
      </div>
      {action.notice}
      <Form
        form={form}
        layout="vertical"
        initialValues={
          { ...(project || { name: "", context: blankContext, scope: blankScope }),
            deadline_local: project?.context.deadline ? new Date(new Date(project.context.deadline).valueOf() - new Date(project.context.deadline).getTimezoneOffset()*60000).toISOString().slice(0,16) : "" }
        }
        onFinish={async (values) => {
          const {deadline_local, ...body} = values;
          const context = { ...body.context, bidder_name: body.context?.bidder_name || null, project_leader: body.context?.project_leader || null,
            deadline: form.isFieldTouched("deadline_local") ? (deadline_local ? new Date(deadline_local).toISOString() : null) : project?.context.deadline || null };
          const result = await action.mutate(
            mutation<Project>(
              project ? `/projects/${project.project_id}` : "/projects",
              {
                ...body, context,
                ...(project
                  ? { expected_input_revision: project.input_revision }
                  : {}),
              },
              project ? "PATCH" : "POST",
            ),
          );
          if (result) close();
        }}
      >
        <Form.Item name="name" label="项目名称" rules={[{ required: true }]}>
          <Input />
        </Form.Item>
        <div className="two-cols">
          <Form.Item
            name={["context", "bidder_name"]}
            label="投标主体（可选）"
          >
            <Input />
          </Form.Item>
          <Form.Item
            name={["context", "project_leader"]}
            label="拟派负责人（可选）"
          >
            <Input />
          </Form.Item>
        </div>
        <div className="two-cols">
          <Form.Item
            name="deadline_local"
            label="招标截止时间（可选，仅展示）"
          >
            <Input type="datetime-local" />
          </Form.Item>
          <Form.Item
            name={["context", "timezone"]}
            label="业务时区"
            rules={[{ required: true }]}
          >
            <Input />
          </Form.Item>
        </div>
        <Form.Item name={["context", "consortium_members"]} label="联合体成员">
          <Select mode="tags" />
        </Form.Item>
        <Form.Item
          name={["scope", "label"]}
          label="本次范围名称"
          rules={[{ required: true }]}
        >
          <Input />
        </Form.Item>
        <Form.Item name={["scope", "requirement_domains"]} label="要求领域">
          <Checkbox.Group
            options={[
              { label: "供应商", value: "supplier" },
              { label: "商务", value: "commercial" },
              { label: "未知/待澄清", value: "unknown" },
            ]}
          />
        </Form.Item>
        <Form.Item name={["scope", "selection_mode"]} label="范围方式">
          <Select
            options={[
              { label: "人工选择", value: "human_selected" },
              { label: "章节提取", value: "section_extraction" },
            ]}
          />
        </Form.Item>
        <Form.Item name={["scope", "source_clause_labels"]} label="条款标记">
          <Select mode="tags" />
        </Form.Item>
        <Form.Item name={["scope", "section_titles"]} label="章节提示">
          <Select mode="tags" />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={action.busy}>
          保存项目
        </Button>
      </Form>
    </>
  );
}
export default function Projects() {
  const [items, setItems] = useState<Project[]>([]),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true),
    [create, setCreate] = useState(false);
  async function refresh() {
    try {
      const result = await get<{ items: Project[] }>("/projects");
      setItems(result.items);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    const c = new AbortController();
    get<{ items: Project[] }>("/projects", c.signal)
      .then((r) => setItems(r.items))
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, []);
  return (
    <>
      <TenderStart refresh={refresh} />
      <div className="page-heading">
        <div>
          <div className="eyebrow">PROJECT WORKSPACE</div>
          <Typography.Title level={2}>项目工作区</Typography.Title>
          <p>从招标原文到材料证据，每一步保留来源与版本。</p>
        </div>
        <Button type="primary" size="large" onClick={() => setCreate(true)}>
          高级：手动创建项目
        </Button>
      </div>
      {error && (
        <Alert
          type="error"
          message={error}
          action={<Button onClick={() => void refresh()}>重新读取</Button>}
        />
      )}
      <Card>
        <Table
          rowKey="project_id"
          loading={loading}
          dataSource={items}
          pagination={{ pageSize: 12 }}
          columns={[
            {
              title: "项目",
              render: (_, p) => (
                <>
                  <Link
                    to={`/projects/${p.project_id}/requirements`}
                    className="project-name"
                  >
                    {p.name}
                  </Link>
                  <div className="muted">{p.project_id}</div>
                </>
              ),
            },
            { title: "投标主体", render: (_, p) => p.context.bidder_name || "待补充" },
            { title: "范围", render: (_, p) => p.scope.label },
            { title: "输入版本", dataIndex: "input_revision" },
            { title: "状态", render: (_, p) => <Status value={p.state} /> },
          ]}
          locale={{ emptyText: "暂无文件，请直接上传招标文件开始" }}
        />
      </Card>
      <Modal
        title="创建项目"
        open={create}
        onCancel={() => setCreate(false)}
        footer={null}
        destroyOnHidden
      >
        <ProjectForm close={() => setCreate(false)} refresh={refresh} />
      </Modal>
      <Space className="footnote">
        <Link to="/legacy">历史服务概览</Link>
        <span>业务数据保存在后端；浏览器不保存业务确认结果。</span>
      </Space>
    </>
  );
}
