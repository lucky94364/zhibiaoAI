import { useCallback, useEffect, useRef, useState } from "react";
import {
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useParams,
} from "react-router-dom";
import { Alert, Button, Card, Modal, Space, Spin, Tag, Typography } from "antd";
import { ApiError, get } from "../../api/client";
import type {
  Activity,
  Capabilities,
  ChecklistProjection,
  FileRecord,
  Material,
  Matrix,
  Project,
  Ref,
  Requirement,
  Bag,
} from "../../api/types";
import {
  Details,
  useMutation,
  WorkspaceContext,
  type WorkspaceData,
} from "./shared";
import { ProjectForm } from "./Projects";
import Requirements from "./Requirements";
import Materials from "./Materials";
import EvidenceManifest from "./EvidenceManifest";
import MaterialClassification from "./MaterialClassification";
import Checks from "./Checks";
import Tasks from "./Tasks";
import Source from "./Source";
import Supplement from "./Supplement";
/** Every refresh reads authoritative backend state. Old reads are aborted and
 * generation-fenced; a late response from a previous page cannot replace data.
 * Polling reads only, stops on terminal tasks, unmount, error or 720 iterations.
 */
export default function Workspace() {
  const { id = "" } = useParams(),
    location = useLocation(),
    [data, setData] = useState<WorkspaceData>(),
    [readError, setReadError] = useState(""),
    [pollStopped, setPollStopped] = useState(false),
    [citation, setCitation] = useState<Ref>(),
    [supplement, setSupplement] = useState<{ id?: string }>(),
    [edit, setEdit] = useState<Project>();
  const generation = useRef(0),
    controller = useRef<AbortController | undefined>(undefined),
    live = useRef(true),
    latest = useRef<WorkspaceData | undefined>(undefined),
    halted = useRef(false),
    polls = useRef(0),
    inflight = useRef(false);
  const refresh = useCallback(async () => {
    controller.current?.abort();
    const c = new AbortController();
    controller.current = c;
    const n = ++generation.current;
    inflight.current = true;
    try {
      const path = `/projects/${encodeURIComponent(id)}`;
      const [
        project,
        files,
        requirements,
        materials,
        matrix,
        activity,
        capabilities,
        intake,
        checklist,
      ] = await Promise.all([
        get<Project>(path, c.signal),
        get<{ items: FileRecord[] }>(path + "/files", c.signal),
        get<{ items: Requirement[]; extraction: Bag | null }>(
          path + "/requirements",
          c.signal,
        ),
        get<{ items: Material[] }>(
          path + "/materials?include_history=true",
          c.signal,
        ),
        get<Matrix>(path + "/checks", c.signal),
        get<Activity>(path + "/activity", c.signal),
        get<Capabilities>("/capabilities", c.signal),
        get<Bag>(path + "/tender-intake", c.signal),
        get<ChecklistProjection>(path + "/checklist", c.signal).catch(
          (error) => {
            // A still-running older backend has no checklist route. Keep the
            // rest of the workbench usable and explain the missing projection
            // instead of blanking the whole project page.
            if (error instanceof ApiError && error.status === 404) return null;
            throw error;
          },
        ),
      ]);
      if (!live.current || c.signal.aborted || n !== generation.current) return;
      const result = {
        project,
        files: files.items,
        requirements: requirements.items,
        extraction: requirements.extraction,
        materials: materials.items,
        matrix,
        activity,
        capabilities,
        intake: intake.intake,
        checklist,
      };
      latest.current = result;
      setData(result);
      setReadError("");
    } catch (e) {
      if (!c.signal.aborted && live.current) {
        setReadError((e as Error).message);
        setPollStopped(true);
        halted.current = true;
      }
    } finally {
      if (n === generation.current) inflight.current = false;
    }
  }, [id]);
  useEffect(() => {
    live.current = true;
    void refresh();
    const timer = window.setInterval(() => {
      if (inflight.current || halted.current) return;
      if (
        !["parsing", "waiting_extraction", "extracting"].includes(latest.current?.intake?.stage) &&
        !latest.current?.activity.jobs.some((j) =>
          ["queued", "running"].includes(j.state),
        )
      )
        return;
      if (polls.current >= 720) {
        setPollStopped(true);
        halted.current = true;
        return;
      }
      polls.current++;
      void refresh();
    }, 5000);
    return () => {
      live.current = false;
      generation.current++;
      controller.current?.abort();
      clearInterval(timer);
    };
  }, [refresh]);
  const manual = useCallback(async () => {
    polls.current = 0;
    halted.current = false;
    setPollStopped(false);
    await refresh();
  }, [refresh]);
  const action = useMutation(manual);
  if (!data || data.project.project_id !== id)
    return readError ? (
      <Alert
        type="error"
        message="工作区加载失败"
        description={readError}
        action={<Button onClick={() => void manual()}>重新读取</Button>}
      />
    ) : (
      <Spin tip="读取后端工作区">
        <div style={{ minHeight: 200 }} />
      </Spin>
    );
  const active = data.activity.jobs.filter((j) =>
    ["queued", "running"].includes(j.state),
  );
  return (
    <WorkspaceContext.Provider
      value={{
        ...data,
        refresh: manual,
        busy: action.busy,
        notice: action.notice,
        mutate: action.mutate,
        source: setCitation,
        operation: (id) => setSupplement({ id }),
      }}
    >
      <div className="project-bar">
        <div>
          <Link to="/projects">← 全部项目</Link>
          <Typography.Title level={2}>{data.project.name}</Typography.Title>
          <p>
            {data.project.context.bidder_name || "投标主体未配置"} · 负责人{" "}
            {data.project.context.project_leader || "未配置"} ·{" "}
            <Tag>输入版本 {data.project.input_revision}</Tag>
          </p>
        </div>
        <Space wrap>
          <Button disabled={action.busy} onClick={() => setEdit(data.project)}>
            高级设置（可选）
          </Button>
          <Button onClick={() => void manual()}>刷新后端数据</Button>
        </Space>
      </div>
      <div className="scope-strip">
        本次范围：{data.project.scope.label} · 截止时间{" "}
        {data.project.context.deadline ? new Date(data.project.context.deadline).toLocaleString("zh-CN") : "未配置（不限制操作）"} · 时区 {data.project.context.timezone}
        <Details
          value={{ context: data.project.context, scope: data.project.scope }}
          title="完整上下文与范围"
        />
      </div>
      <Alert
        className="section-gap"
        type={data.capabilities.is_simulated ? "warning" : "info"}
        message={
          data.capabilities.is_simulated
            ? "当前后端为模拟AI模式"
            : `后端模型模式：${data.capabilities.ai_provider}`
        }
        description={`材料图像能力：${data.capabilities.material_multimodal}。任务模式与每条结果来源另行保留；连通不等于业务准确率或真实性认证。`}
      />
      {readError && (
        <Alert
          type="error"
          message="数据读取失败，当前页面保留上次读取内容"
          description={readError}
        />
      )}
      {action.notice}
      {pollStopped && (
        <Alert
          type="warning"
          message="自动读取已暂停，请手动刷新继续观察任务"
        />
      )}
      {active.length > 0 && (
        <Alert
          type="info"
          message={`${active.length} 个任务排队或执行中 · 每5秒读取，最多720轮`}
          description="刷新/重启后从持久任务恢复；后台任务不会因离页而取消。"
        />
      )}
      <nav className="workspace-tabs">
        {[
          ["requirements", "要求清单"],
          ["materials", "文件与材料"],
          ["evidence", "证据清单"],
          ["classification", "材料归类"],
          ["checks", "核验与待办"],
          ["tasks", "任务记录"],
        ].map(([path, title]) => (
          <Link
            key={path}
            className={location.pathname.endsWith(path) ? "active" : ""}
            to={`/projects/${id}/${path}`}
          >
            {title}
          </Link>
        ))}
      </nav>
      <Routes>
        <Route path="requirements" element={<Requirements />} />
        <Route path="materials" element={<Materials />} />
        <Route path="evidence" element={<EvidenceManifest />} />
        <Route path="classification" element={<MaterialClassification />} />
        <Route path="checks" element={<Checks />} />
        <Route path="tasks" element={<Tasks />} />
        <Route path="*" element={<Navigate to="requirements" replace />} />
      </Routes>
      {citation && (
        <Source
          pid={id}
          refValue={citation}
          close={() => setCitation(undefined)}
        />
      )}
      {supplement && (
        <Supplement
          key={supplement.id || "new"}
          id={supplement.id}
          close={() => setSupplement(undefined)}
        />
      )}
      <Modal
        title="高级设置（可选）"
        open={!!edit}
        onCancel={() => setEdit(undefined)}
        footer={null}
        width={720}
        destroyOnHidden
      >
        {edit && (
          <ProjectForm
            key={edit.input_revision}
            project={edit}
            close={() => setEdit(undefined)}
            refresh={manual}
          />
        )}
      </Modal>
      <Card className="footnote">
        仅展示本范围的要求、证据与待办；未实现整体资格决定、总评分、导出或响应编写。
      </Card>
    </WorkspaceContext.Provider>
  );
}
