import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Collapse,
  Form,
  Input,
  Modal,
  Select,
  Space,
} from "antd";
import { Link } from "react-router-dom";
import { TenderStart } from "./TenderIntake";
import { get } from "../../api/client";
import type { Context, Project, Scope } from "../../api/types";
import { mutation, useMutation } from "./shared";
import { friendlyError, formatDate, projectStatus, Status } from "./presentation";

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

const TIMEZONE_OPTIONS = [
  { value: "Asia/Shanghai", label: "北京时间" },
  { value: "Asia/Hong_Kong", label: "香港时间" },
  { value: "Asia/Taipei", label: "台北时间" },
  { value: "Asia/Tokyo", label: "日本时间" },
  { value: "Asia/Singapore", label: "新加坡时间" },
  { value: "UTC", label: "协调世界时" },
];

/** 项目资料表单：只让用户填写业务上真正需要的信息。
 * 上下文/范围整体随当前版本提交，避免只改名字时静默丢失范围设置。
 */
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
  const deadlineLocal = project?.context.deadline
    ? new Date(new Date(project.context.deadline).valueOf() - new Date(project.context.deadline).getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16)
    : "";

  return (
    <>
      <p className="form-intro">
        {project
          ? "这些信息用于清单展示、提醒和核验范围；修改后不会自动改变已有核验结论。"
          : "可以先建一个空项目，也可以直接上传招标文件，系统会自动创建项目。"}
      </p>
      {action.notice}
      <Form
        form={form}
        layout="vertical"
        requiredMark="optional"
        initialValues={{
          ...(project || { name: "", context: blankContext, scope: blankScope }),
          deadline_local: deadlineLocal,
        }}
        onFinish={async (values) => {
          const { deadline_local, ...body } = values;
          const context = {
            ...blankContext,
            ...(body.context || {}),
            bidder_name: body.context?.bidder_name?.trim() || null,
            project_leader: body.context?.project_leader?.trim() || null,
            deadline: form.isFieldTouched("deadline_local")
              ? deadline_local
                ? new Date(deadline_local).toISOString()
                : null
              : project?.context.deadline || null,
            consortium_members: body.context?.consortium_members || [],
          };
          const scope = {
            ...(body.scope || project?.scope || blankScope),
            label: body.scope?.label?.trim() || "供应商与商务要求",
            requirement_domains: body.scope?.requirement_domains?.length
              ? body.scope.requirement_domains
              : blankScope.requirement_domains,
          };
          const result = await action.mutate(
            mutation<Project>(
              project ? `/projects/${project.project_id}` : "/projects",
              {
                ...body,
                name: body.name?.trim(),
                context,
                scope,
                ...(project ? { expected_input_revision: project.input_revision } : {}),
              },
              project ? "PATCH" : "POST",
            ),
          );
          if (result) close();
        }}
      >
        <Form.Item
          name="name"
          label="项目名称"
          rules={[{ required: true, message: "请填写项目名称" }]}
        >
          <Input placeholder="例如：数字孪生大屏设备采购" maxLength={120} />
        </Form.Item>
        <div className="two-cols">
          <Form.Item name={["context", "bidder_name"]} label="投标主体">
            <Input placeholder="公司全称，可稍后补充" />
          </Form.Item>
          <Form.Item name={["context", "project_leader"]} label="项目负责人">
            <Input placeholder="姓名，可稍后补充" />
          </Form.Item>
        </div>
        <div className="two-cols">
          <Form.Item name="deadline_local" label="投标截止时间" extra="仅用于展示，不会限制操作。">
            <Input type="datetime-local" />
          </Form.Item>
          <Form.Item name={["context", "timezone"]} label="业务时区" extra="默认北京时间，一般不用修改。">
            <Select
              showSearch
              optionFilterProp="label"
              options={[
                ...TIMEZONE_OPTIONS,
                ...(TIMEZONE_OPTIONS.some((item) => item.value === (project?.context.timezone || "Asia/Shanghai"))
                  ? []
                  : [{ value: project?.context.timezone || "Asia/Shanghai", label: "其他时区" }]),
              ]}
            />
          </Form.Item>
        </div>
        <Form.Item name={["context", "consortium_members"]} label="联合体成员" extra="如有联合体，填写成员单位。">
          <Select mode="tags" placeholder="输入后回车添加" />
        </Form.Item>

        <Collapse
          ghost
          className="advanced-collapse"
          items={[
            {
              key: "scope",
              label: "高级：核验范围（一般不用改）",
              children: (
                <>
                  <p className="form-hint">
                    默认只核验供应商资格与商务要求；技术评审、程序性条款会单独保留，不被误算成材料缺失。
                    只有在需要只提取招标文件的某些章节时，才调整下面的设置。
                  </p>
                  <Form.Item name={["scope", "label"]} label="范围说明" rules={[{ required: true }]}>
                    <Input />
                  </Form.Item>
                  <Form.Item name={["scope", "requirement_domains"]} label="纳入哪些要求">
                    <Checkbox.Group
                      options={[
                        { label: "供应商资格", value: "supplier" },
                        { label: "商务要求", value: "commercial" },
                        { label: "暂未分类", value: "unknown" },
                      ]}
                    />
                  </Form.Item>
                  <Form.Item name={["scope", "selection_mode"]} label="清单来源">
                    <Select
                      options={[
                        { label: "人工指定", value: "human_selected" },
                        { label: "按章节自动提取", value: "section_extraction" },
                      ]}
                    />
                  </Form.Item>
                  <Form.Item name={["scope", "source_clause_labels"]} label="指定条款关键词">
                    <Select mode="tags" placeholder="一般不用填写" />
                  </Form.Item>
                  <Form.Item name={["scope", "section_titles"]} label="指定章节标题">
                    <Select mode="tags" placeholder="一般不用填写" />
                  </Form.Item>
                </>
              ),
            },
          ]}
        />

        <div className="form-actions">
          <Button onClick={close}>取消</Button>
          <Button type="primary" htmlType="submit" loading={action.busy}>
            {project ? "保存修改" : "创建项目"}
          </Button>
        </div>
      </Form>
    </>
  );
}

export default function Projects() {
  const [items, setItems] = useState<Project[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [create, setCreate] = useState(false);

  async function refresh() {
    try {
      const result = await get<{ items: Project[] }>("/projects");
      setItems(result.items);
      setError("");
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const c = new AbortController();
    get<{ items: Project[] }>("/projects", c.signal)
      .then((r) => setItems(r.items))
      .catch((e) => {
        if (!c.signal.aborted) setError(friendlyError(e));
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, []);

  return (
    <div className="projects-page">
      <section className="home-hero">
        <div className="hero-copy">
          <span className="hero-kicker">投标材料核验 · 从读标开始</span>
          <h1>
            把一份厚重的招标文件，
            <br />
            变成一张能执行的检查清单。
          </h1>
          <p>
            自动提取资格与商务要求，逐项对照企业材料，标出缺口、疑问和需要人工确认的地方。
            能定位到原文的结论都会带页码；定位不到时会明确说明。
          </p>
          <div className="hero-points">
            <span>原文定位</span>
            <span>逐项核验</span>
            <span>补材留痕</span>
          </div>
        </div>
        <TenderStart refresh={refresh} />
      </section>

      <section className="project-section">
        <div className="section-head">
          <div>
            <h2>我的项目</h2>
            <p>继续处理已有项目，或从一份新的招标文件开始。</p>
          </div>
          <Button className="ghost-button" onClick={() => setCreate(true)}>
            + 新建空白项目
          </Button>
        </div>

        {error && (
          <Alert
            className="section-gap"
            type="error"
            showIcon
            message="项目列表暂时没有加载出来"
            description={error}
            action={<Button onClick={() => void refresh()}>重试</Button>}
          />
        )}

        {loading ? (
          <div className="project-grid">
            {[0, 1, 2, 3].map((i) => (
              <div className="project-card skeleton-card" key={i}>
                <span className="skeleton-line short" />
                <span className="skeleton-line title" />
                <span className="skeleton-line" />
                <span className="skeleton-line half" />
              </div>
            ))}
          </div>
        ) : items.length ? (
          <div className="project-grid">
            {items.map((p) => (
              <Link className="project-card" to={`/projects/${p.project_id}/overview`} key={p.project_id}>
                <div className="project-card-top">
                  <Status value={p.state} meta={projectStatus(p.state)} />
                  <span className="project-arrow" aria-hidden="true">→</span>
                </div>
                <h3>{p.name}</h3>
                <div className="project-meta">
                  <span>
                    <b>投标主体</b>
                    {p.context.bidder_name || "待补充"}
                  </span>
                  <span>
                    <b>投标截止</b>
                    {p.context.deadline ? formatDate(p.context.deadline, p.context.timezone) : "未设置"}
                  </span>
                </div>
                <div className="project-card-foot">
                  <span>{p.scope.label || "供应商与商务要求"}</span>
                  <span className="go-text">进入项目</span>
                </div>
              </Link>
            ))}
          </div>
        ) : (
          !error && (
            <div className="empty-panel">
              <div className="empty-illustration" aria-hidden="true">▤</div>
              <h3>还没有项目</h3>
              <p>上传一份招标文件，系统会自动创建项目并开始提取要求。</p>
            </div>
          )
        )}
      </section>

      <Modal
        title={create ? "新建项目" : "项目设置"}
        open={create}
        onCancel={() => setCreate(false)}
        footer={null}
        width={620}
        destroyOnHidden
      >
        <ProjectForm close={() => setCreate(false)} refresh={refresh} />
      </Modal>

      <div className="home-note">
        <span>当前版本聚焦供应商资格与商务要求核验</span>
        <span>技术评审、最终投标决策不在本次自动判断范围</span>
      </div>
    </div>
  );
}
