import { useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Input,
  Radio,
  Select,
  Space,
  Typography,
} from "antd";
import { intentKey, write } from "../../api/client";
import type { FileRecord, Operation } from "../../api/types";
import { Details, mutation, Status, useWorkspace } from "./shared";
/** The browser uploads pending bytes then references them in one durable S09
 * operation. Only the backend decides readiness, switch and recheck scope. */
export default function Supplement({
  id,
  close,
}: {
  id?: string;
  close: () => void;
}) {
  const w = useWorkspace(),
    [oid, setOid] = useState(id),
    [kind, setKind] = useState("add"),
    [target, setTarget] = useState<string>(),
    [ids, setIds] = useState<string[]>([]),
    [reason, setReason] = useState(""),
    [baseRevision] = useState(w.project.input_revision);
  const operation = w.activity.operations.find((o) => o.operation_id === oid);
  const available = w.files.filter(
    (f) =>
      f.source_kind === "material" &&
      f.active_state === "pending" &&
      !f.supplement_operation_id,
  );
  const parent =
    operation && w.activity.jobs.find((j) => j.job_id === operation.job_id);
  async function upload(file?: File) {
    if (!file) return;
    const body = new FormData();
    body.set("file", file);
    body.set("source_kind", "material");
    const key = intentKey();
    const result = await w.mutate(() =>
      write<FileRecord>(`/projects/${w.project.project_id}/files`, body, key),
    );
    if (result)
      setIds((prev) =>
        kind === "replace" ? [result.file_id] : [...prev, result.file_id],
      );
  }
  return (
    <Drawer title="补材与版本替换" width={720} open onClose={close}>
      {w.notice}
      <Space wrap>
        <Button
          onClick={() => {
            setOid(undefined);
            setIds([]);
          }}
        >
          新建补材操作
        </Button>
        <Select
          aria-label="查看既有补材操作"
          placeholder="查看持久操作"
          value={oid}
          onChange={setOid}
          style={{ width: 400 }}
          options={w.activity.operations.map((o) => ({
            value: o.operation_id,
            label: `${o.operation_id} · ${o.state}`,
          }))}
        />
      </Space>
      {oid && !operation ? (
        <Alert
          className="section-gap"
          type="warning"
          message="操作尚未读到，刷新后重试"
        />
      ) : operation ? (
        <>
          <Typography.Title level={4}>
            {operation.operation === "replace" ? "替换" : "新增"}操作
          </Typography.Title>
          <Status value={operation.state} />
          <p>{operation.operation_id}</p>
          <Alert
            type={
              operation.state === "failed" ||
              operation.state === "recheck_failed"
                ? "error"
                : "info"
            }
            message={
              operation.details.committed_revision
                ? `材料已切换为输入版本 ${operation.details.committed_revision}`
                : "尚未提交切换，旧有效版本保留"
            }
            description={
              operation.details.committed_revision
                ? "重检失败不会回滚已切换材料；处理状态与业务复核状态分开。"
                : "解析或提取未满足完整门槛时，新文件保持pending，不替代旧证据。"
            }
          />
          {operation.error && (
            <Alert
              className="section-gap"
              type="error"
              message={operation.error.message}
              description={
                <Details value={operation.error} title="失败阶段与原因" />
              }
            />
          )}
          <p>
            父任务 {operation.job_id} ·{" "}
            <Status value={parent?.state || "未读到"} />
          </p>
          {parent && ["failed", "interrupted"].includes(parent.state) && (
            <Button
              disabled={w.busy}
              onClick={() =>
                void w.mutate(mutation(`/jobs/${operation.job_id}/retry`, {}))
              }
            >
              显式重试补材父任务
            </Button>
          )}
          <Typography.Title level={5}>
            解析 / 提取 / 重检子任务
          </Typography.Title>
          {Object.entries(operation.details.children || {}).map(
            ([phase, jid]) => (
              <p key={phase}>
                {phase} <code>{String(jid)}</code>{" "}
                <Status
                  value={
                    w.activity.jobs.find((j) => j.job_id === jid)?.state ||
                    "待读取"
                  }
                />
              </p>
            ),
          )}
          <Details
            value={operation.details.impact_reasons}
            title={`受影响要求与原因（${operation.affected_requirement_ids.length}）`}
          />
          <Details
            value={operation.details.extraction_coverage}
            title="本次提取覆盖"
          />
          <Details value={operation} title="操作完整记录" />
        </>
      ) : (
        <>
          <Alert
            className="section-gap"
            type="info"
            message="先保存pending新文件，再创建补材。提交门槛、影响范围和结果沿用均由服务端判断。"
          />
          <Radio.Group
            className="section-gap"
            value={kind}
            onChange={(e) => {
              setKind(e.target.value);
              setIds([]);
            }}
            options={[
              { label: "新增材料", value: "add" },
              { label: "替换有效版本", value: "replace" },
            ]}
          />
          {kind === "replace" && (
            <>
              <p>选择当前有效材料文件</p>
              <Select
                aria-label="替换目标文件"
                value={target}
                onChange={setTarget}
                style={{ width: "100%" }}
                options={w.files
                  .filter(
                    (f) =>
                      f.source_kind === "material" &&
                      f.active_state === "active",
                  )
                  .map((f) => ({
                    value: f.file_id,
                    label: `${f.original_name} · v${f.version_no} · ${f.file_id}`,
                  }))}
              />
            </>
          )}
          <p>上传补充文件（上传不代表生效）</p>
          <input
            aria-label="上传补材文件"
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.doc,.docx"
            disabled={w.busy}
            onChange={(e) => {
              void upload(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <p>选择已保存、未占用的pending文件</p>
          <Select
            aria-label="补材pending文件"
            mode="multiple"
            value={ids}
            onChange={(values) =>
              setIds(kind === "replace" ? values.slice(-1) : values)
            }
            style={{ width: "100%" }}
            options={available.map((f) => ({
              value: f.file_id,
              label: `${f.original_name} · ${f.file_id}`,
            }))}
          />
          <p>补材原因</p>
          <Input.TextArea
            aria-label="补材原因"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <Button
            className="section-gap"
            type="primary"
            loading={w.busy}
            disabled={
              !ids.length || !reason.trim() || (kind === "replace" && !target)
            }
            onClick={async () => {
              const result = await w.mutate(
                mutation<Operation>(
                  `/projects/${w.project.project_id}/supplements`,
                  {
                    operation: kind,
                    new_file_ids: ids,
                    expected_input_revision: baseRevision,
                    reason,
                    ...(kind === "replace" ? { target_file_id: target } : {}),
                  },
                ),
              );
              if (result) setOid(result.operation_id);
            }}
          >
            创建并处理补材
          </Button>
          <p className="muted">
            受影响旧缺失项和潜在冲突项会一起重检，不能在这里缩小服务器重检范围。
          </p>
        </>
      )}
    </Drawer>
  );
}
