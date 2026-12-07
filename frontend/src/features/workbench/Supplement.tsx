import { useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Input,
  Select,
  Space,
  Typography,
} from "antd";
import { intentKey, write } from "../../api/client";
import type { FileRecord, Operation } from "../../api/types";
import { mutation, Status, useWorkspace } from "./shared";
import { cleanText, label, userText } from "./presentation";

const operationText: Record<string, string> = {
  supplement: "补充材料",
  add: "补充材料",
  replace: "替换材料",
};
const phaseText: Record<string, string> = {
  parse: "识别补充文件",
  extract: "提取材料信息",
  recheck: "重新核验受影响的要求",
  publish: "保存新材料版本",
};

/** 补材抽屉把“上传、检查、生效、重检”讲清楚。
 * 浏览器只上传 pending 文件，是否切换有效版本和重检范围完全由后端决定。
 */
export default function Supplement({
  id,
  close,
}: {
  id?: string;
  close: () => void;
}) {
  const w = useWorkspace();
  const [oid, setOid] = useState(id);
  const [kind, setKind] = useState<"add" | "replace">("add");
  const [target, setTarget] = useState<string>();
  const [ids, setIds] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [baseRevision] = useState(w.project.input_revision);
  const [error, setError] = useState("");

  const operation = w.activity.operations.find((o) => o.operation_id === oid);
  const available = w.files.filter(
    (f) =>
      f.source_kind === "material" &&
      f.active_state === "pending" &&
      !f.supplement_operation_id,
  );
  const activeFiles = w.files.filter(
    (f) => f.source_kind === "material" && f.active_state === "active",
  );
  const parent = operation && w.activity.jobs.find((j) => j.job_id === operation.job_id);
  const parentFailed = parent && ["failed", "interrupted"].includes(parent.state);

  async function upload(file?: File) {
    if (!file) return;
    setError("");
    const body = new FormData();
    body.set("file", file);
    body.set("source_kind", "material");
    const key = intentKey();
    const result = await w.mutate(() =>
      write<FileRecord>(`/projects/${w.project.project_id}/files`, body, key),
    );
    if (result) {
      setIds((prev) => (kind === "replace" ? [result.file_id] : [...prev, result.file_id]));
    }
  }

  return (
    <Drawer title="补充或替换材料" width={720} open onClose={close}>
      {w.activity.operations.length > 0 && (
        <div className="existing-operation">
          <Select
            allowClear
            placeholder="查看已有的材料变更记录"
            value={oid}
            onChange={(value) => {
              setOid(value);
              setError("");
            }}
            options={w.activity.operations.map((o) => ({
              value: o.operation_id,
              label: `${operationText[o.operation] || "材料变更"} · ${operationLabel(o.state)}`,
            }))}
          />
          {oid && (
            <Button
              onClick={() => {
                setOid(undefined);
                setIds([]);
                setError("");
              }}
            >
              新建
            </Button>
          )}
        </div>
      )}

      {oid && !operation ? (
        <Alert type="warning" showIcon message="这条记录暂时读不到，请刷新后再看" />
      ) : operation ? (
        <OperationView
          operation={operation}
          parentState={parent?.state}
          parentFailed={!!parentFailed}
          busy={w.busy}
          retry={() => void w.mutate(mutation(`/jobs/${operation.job_id}/retry`, {}))}
        />
      ) : (
        <>
          <Alert
            type="info"
            showIcon
            message="上传不等于生效"
            description="新文件会先保存为待处理；只有文件能正常识别、材料能提取，系统才会替换旧材料并重新核验受影响的要求。"
          />

          <div className="choice-row">
            {[
              ["add", "补充材料", "为现有要求增加新的证明文件"],
              ["replace", "替换材料", "用更清晰或更新的文件替换当前有效版本"],
            ].map(([value, title, hint]) => (
              <button
                key={value}
                className={kind === value ? "active" : ""}
                onClick={() => {
                  setKind(value as "add" | "replace");
                  setIds([]);
                  setError("");
                }}
              >
                <b>{title}</b>
                <span>{hint}</span>
              </button>
            ))}
          </div>

          {kind === "replace" && (
            <div className="field-block">
              <label className="field-label">要替换哪一份材料文件</label>
              <Select
                value={target}
                onChange={setTarget}
                placeholder="选择当前有效文件"
                options={activeFiles.map((f) => ({
                  value: f.file_id,
                  label: `${cleanText(f.original_name)}${f.version_no > 1 ? `（第 ${f.version_no} 版）` : ""}`,
                }))}
              />
              <p className="muted">替换后旧文件会保留为历史版本，不会删除。</p>
            </div>
          )}

          <div className="field-block">
            <label className="field-label">{kind === "replace" ? "上传替换文件" : "上传补充文件"}</label>
            <label className="upload-button">
              {w.busy ? "正在上传…" : "选择文件"}
              <input
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.doc,.docx"
                disabled={w.busy}
                onChange={(e) => {
                  void upload(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </label>
            <span className="muted">支持 PDF、图片和 Word。上传后还需要等待系统检查。</span>
          </div>

          <div className="field-block">
            <label className="field-label">已上传的文件</label>
            <Select
              mode="multiple"
              value={ids}
              onChange={(values) => setIds(kind === "replace" ? values.slice(-1) : values)}
              placeholder="选择刚上传的文件"
              options={available.map((f) => ({
                value: f.file_id,
                label: `${cleanText(f.original_name)}${f.parse_state === "succeeded" ? " · 已识别" : " · 待识别"}`,
              }))}
            />
            {available.length === 0 && <p className="muted">还没有待处理的新文件，先上传一份。</p>}
          </div>

          <div className="field-block">
            <label className="field-label">为什么要补充或替换</label>
            <Input.TextArea
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="例如：原合同缺少签字页，补充完整扫描件；或营业执照已更新。"
            />
          </div>

          {error && <p className="form-error">{error}</p>}
          <div className="form-actions">
            <Button onClick={close}>取消</Button>
            <Button
              type="primary"
              loading={w.busy}
              disabled={!ids.length || !reason.trim() || (kind === "replace" && !target)}
              onClick={async () => {
                setError("");
                const result = await w.mutate(
                  mutation<Operation>(`/projects/${w.project.project_id}/supplements`, {
                    operation: kind,
                    new_file_ids: ids,
                    expected_input_revision: baseRevision,
                    reason,
                    ...(kind === "replace" ? { target_file_id: target } : {}),
                  }),
                );
                if (result) setOid(result.operation_id);
              }}
            >
              提交处理
            </Button>
          </div>
          <p className="page-footnote">
            受影响的要求会一起重新核验，不能只选一部分；旧结论在重检完成前仍然有效，但不会被当成新结论。
          </p>
        </>
      )}
    </Drawer>
  );
}

function OperationView({
  operation,
  parentState,
  parentFailed,
  busy,
  retry,
}: {
  operation: Operation;
  parentState?: string;
  parentFailed: boolean;
  busy: boolean;
  retry: () => void;
}) {
  const w = useWorkspace();
  const committed = !!operation.details.committed_revision;
  const children = Object.entries(operation.details.children || {}).map(([phase, jid]) => ({
    phase,
    state: w.activity.jobs.find((j) => j.job_id === jid)?.state,
  }));
  return (
    <div className="operation-view">
      <Typography.Title level={4}>
        {operationText[operation.operation] || "材料变更"}
      </Typography.Title>
      <div className="mini-tags">
        <Status value={operation.state} />
        <span className="muted">{operationLabel(operation.state)}</span>
      </div>

      <Alert
        type={operation.state === "failed" || operation.state === "recheck_failed" ? "error" : "info"}
        showIcon
        message={committed ? "新材料已经替换旧版本" : "旧材料仍然有效"}
        description={
          committed
            ? "替换完成后会重新核验受影响的要求。即使重检没有完成，新材料版本也不会自动回滚。"
            : "系统还在检查新文件。只有识别和提取都满足条件，新文件才会替换旧材料；在此之前旧证据仍然有效。"
        }
      />

      {operation.error && (
        <Alert
          type="error"
          showIcon
          message="这次材料变更没有全部完成"
          description={operationError(operation.error)}
        />
      )}

      <section className="detail-section">
        <h3>处理进度</h3>
        <div className="operation-steps">
          <div className="operation-step">
            <span className={parentState === "succeeded" ? "done" : parentState === "failed" ? "failed" : "active"} />
            <div>
              <b>检查新文件</b>
              <span>{parentState ? label(parentState) : "等待处理"}</span>
            </div>
          </div>
          {children.map((child) => (
            <div className="operation-step" key={child.phase}>
              <span className={child.state === "succeeded" ? "done" : child.state === "failed" ? "failed" : "active"} />
              <div>
                <b>{phaseText[child.phase] || "处理材料"}</b>
                <span>{child.state ? label(child.state) : "等待前一步"}</span>
              </div>
            </div>
          ))}
        </div>
        {parentFailed && (
          <Button disabled={busy} onClick={retry}>
            重试这次材料变更
          </Button>
        )}
      </section>

      <section className="detail-section">
        <h3>影响范围</h3>
        <p>
          {operation.affected_requirement_ids.length
            ? `会影响 ${operation.affected_requirement_ids.length} 条要求，处理完成后会一起重新核验。`
            : "没有识别到直接受影响的要求。"}
        </p>
        {committed && (
          <p className="muted">新材料已生效；旧结果在重检完成前不会自动变成新结论。</p>
        )}
      </section>

      <div className="drawer-actions">
        <Button type="primary" onClick={() => void w.refresh()}>
          刷新查看最新状态
        </Button>
      </div>
    </div>
  );
}

function operationLabel(state: string) {
  const map: Record<string, string> = {
    pending: "等待处理",
    queued: "排队中",
    running: "处理中",
    awaiting_input: "等待补充",
    ready: "可以提交",
    succeeded: "已生效",
    failed: "处理失败",
    recheck_failed: "材料已替换，重检未完成",
    interrupted: "处理中断",
  };
  return map[state] || "处理中";
}

function operationError(error: Record<string, unknown>) {
  const message = userText(error.message);
  if (message) return message;
  if (error.code === "FILE_PARSE_FAILED") return "新文件没有成功识别，旧材料继续有效。可以换一份清晰的文件再试。";
  if (error.code === "AI_OUTPUT_INVALID") return "新材料的信息没有通过校验，旧材料继续有效。";
  return "新材料没有满足生效条件，旧材料继续有效。可以检查文件后再试。";
}
