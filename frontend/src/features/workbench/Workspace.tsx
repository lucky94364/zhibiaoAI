import { useCallback, useEffect, useRef, useState } from "react";
import {
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useParams,
} from "react-router-dom";
import { Alert, Button, Modal, Space } from "antd";
import { ApiError, get } from "../../api/client";
import type {
  Activity,
  Bag,
  Capabilities,
  ChecklistProjection,
  FileRecord,
  Material,
  Matrix,
  Project,
  Ref,
  Requirement,
  RequirementBoard,
} from "../../api/types";
import { useMutation, WorkspaceContext, type WorkspaceData } from "./shared";
import { ProjectForm } from "./Projects";
import { formatDate, friendlyError, projectStatus, Status } from "./presentation";
import Overview from "./Overview";
import Requirements from "./Requirements";
import Materials from "./Materials";
import EvidenceManifest from "./EvidenceManifest";
import MaterialClassification from "./MaterialClassification";
import Checks from "./Checks";
import Tasks from "./Tasks";
import Source from "./Source";
import Supplement from "./Supplement";

const TABS = [
  ["overview", "概览"],
  ["requirements", "招标要求"],
  ["materials", "材料库"],
  ["checks", "核验结果"],
  ["evidence", "业绩证据"],
  ["classification", "材料对照"],
  ["records", "处理记录"],
] as const;

/** 每次刷新都读取后端权威状态；旧请求被中止并按代次隔离，迟到的响应
 * 不能覆盖当前页面。轮询只读，遇到终态/离页/错误/上限即停止。 */
export default function Workspace() {
  const { id = "" } = useParams();
  const location = useLocation();
  const [data, setData] = useState<WorkspaceData>();
  const [readError, setReadError] = useState("");
  const [pollStopped, setPollStopped] = useState(false);
  const [citation, setCitation] = useState<Ref>();
  const [supplement, setSupplement] = useState<{ id?: string }>();
  const [edit, setEdit] = useState<Project>();
  const generation = useRef(0);
  const controller = useRef<AbortController | undefined>(undefined);
  const live = useRef(true);
  const latest = useRef<WorkspaceData | undefined>(undefined);
  const halted = useRef(false);
  const polls = useRef(0);
  const inflight = useRef(false);

  const refresh = useCallback(async () => {
    controller.current?.abort();
    const c = new AbortController();
    controller.current = c;
    const n = ++generation.current;
    inflight.current = true;
    try {
      const path = `/projects/${encodeURIComponent(id)}`;
      const [project, files, requirements, materials, matrix, activity, capabilities, intake, checklist, board] =
        await Promise.all([
          get<Project>(path, c.signal),
          get<{ items: FileRecord[] }>(path + "/files", c.signal),
          get<{ items: Requirement[]; extraction: Bag | null }>(path + "/requirements", c.signal),
          get<{ items: Material[] }>(path + "/materials?include_history=true", c.signal),
          get<Matrix>(path + "/checks", c.signal),
          get<Activity>(path + "/activity", c.signal),
          get<Capabilities>("/capabilities", c.signal),
          get<Bag>(path + "/tender-intake", c.signal),
          get<ChecklistProjection>(path + "/checklist", c.signal).catch((error) => {
            // 旧后端可能还没有清单投影；保留其他工作区功能，不把整个项目页打空。
            if (error instanceof ApiError && error.status === 404) return null;
            throw error;
          }),
          get<RequirementBoard>(path + "/requirement-board", c.signal).catch((error) => {
            // 新旧后端并行时，缺板投影只影响“招标要求”页，不阻断材料/核验。
            if (error instanceof ApiError && error.status === 404) return null;
            throw error;
          }),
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
        board,
      };
      latest.current = result;
      setData(result);
      setReadError("");
    } catch (e) {
      if (!c.signal.aborted && live.current) {
        setReadError(friendlyError(e));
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
        !latest.current?.activity.jobs.some((j) => ["queued", "running"].includes(j.state))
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

  if (!data || data.project.project_id !== id) {
    return readError ? (
      <div className="page-state">
        <span className="page-state-mark">!</span>
        <h1>项目暂时打不开</h1>
        <p>{readError}</p>
        <Space wrap>
          <Button type="primary" onClick={() => void manual()}>
            重新加载
          </Button>
          <Link to="/projects" className="secondary-link">
            返回项目列表
          </Link>
        </Space>
      </div>
    ) : (
      <div className="workspace-loading">
        <span className="loading-orbit" />
        <strong>正在加载项目</strong>
        <span>读取招标要求、材料和核验结果…</span>
      </div>
    );
  }

  const active = data.activity.jobs.filter((j) => ["queued", "running"].includes(j.state));
  const tabActive = (path: string) => location.pathname.endsWith(`/${path}`);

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
      <div className="workspace-page">
        <Link to="/projects" className="back-link">
          <span aria-hidden="true">←</span> 全部项目
        </Link>

        <header className="project-head">
          <div className="project-head-main">
            <div className="project-badges">
              <Status value={data.project.state} meta={projectStatus(data.project.state)} />
              <span className="project-scope-chip">{data.project.scope?.label || "供应商资格与商务要求"}</span>
            </div>
            <h1>{data.project.name}</h1>
            <div className="project-facts">
              {data.project.context.bidder_name && (
                <span><b>投标主体</b>{data.project.context.bidder_name}</span>
              )}
              {data.project.context.project_leader && (
                <span><b>项目负责人</b>{data.project.context.project_leader}</span>
              )}
              {data.project.context.deadline && (
                <span>
                  <b>投标截止</b>
                  {formatDate(data.project.context.deadline, data.project.context.timezone)}
                </span>
              )}
              {!data.project.context.bidder_name &&
                !data.project.context.project_leader &&
                !data.project.context.deadline && (
                  <button type="button" className="project-facts-empty" onClick={() => setEdit(data.project)}>
                    补充投标主体、负责人和截止时间
                  </button>
                )}
            </div>
          </div>
          <div className="project-actions">
            <Button onClick={() => setEdit(data.project)}>项目设置</Button>
            <Button type="text" onClick={() => void manual()}>
              刷新
            </Button>
          </div>
        </header>

        <nav className="workspace-tabs" aria-label="项目页面">
          {TABS.map(([path, title]) => (
            <Link
              key={path}
              className={tabActive(path) ? "active" : ""}
              to={`/projects/${id}/${path}`}
            >
              {title}
            </Link>
          ))}
        </nav>

        <div className="workspace-notices">
          {readError && (
            <Alert
              type="warning"
              showIcon
              message="数据没有更新成功，页面保留上一次读取的内容"
              description={readError}
              action={<Button size="small" onClick={() => void manual()}>重试</Button>}
            />
          )}
          {data.capabilities.is_simulated && (
            <Alert
              type="warning"
              showIcon
              message="当前是模拟 AI 演示模式"
              description="页面上的识别和核验结果由模拟服务生成，不能作为真实投标结论。原件、页码和人工确认记录仍会保留。"
            />
          )}
          {pollStopped && !readError && (
            <div className="auto-refresh-note">
              <span>自动更新已暂停，以免持续占用资源。</span>
              <Button size="small" type="link" onClick={() => void manual()}>
                刷新继续
              </Button>
            </div>
          )}
          {active.length > 0 && (
            <div className="running-strip">
              <span className="running-pulse" />
              <span>正在处理 {active.length} 项任务，页面会自动更新</span>
            </div>
          )}
          {action.notice}
        </div>

        <div className="workspace-content">
          <Routes>
            <Route path="overview" element={<Overview />} />
            <Route path="requirements" element={<Requirements />} />
            <Route path="materials" element={<Materials />} />
            <Route path="evidence" element={<EvidenceManifest />} />
            <Route path="classification" element={<MaterialClassification />} />
            <Route path="checks" element={<Checks />} />
            <Route path="records" element={<Tasks />} />
            <Route path="tasks" element={<Navigate to={`/projects/${id}/records`} replace />} />
            <Route path="*" element={<Navigate to={`/projects/${id}/overview`} replace />} />
          </Routes>
        </div>

        <p className="workspace-footnote">
          要求分为材料核验与投标注意事项两类；系统给出的是核对线索，不替代最终投标决策。
        </p>
      </div>

      {citation && <Source pid={id} refValue={citation} close={() => setCitation(undefined)} />}
      {supplement && (
        <Supplement
          key={supplement.id || "new"}
          id={supplement.id}
          close={() => setSupplement(undefined)}
        />
      )}
      <Modal
        title="项目设置"
        open={!!edit}
        onCancel={() => setEdit(undefined)}
        footer={null}
        width={680}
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
    </WorkspaceContext.Provider>
  );
}
