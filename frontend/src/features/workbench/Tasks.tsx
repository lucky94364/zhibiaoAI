import { useState } from "react";
import { Alert, Button, Drawer, Space, Table } from "antd";
import { get } from "../../api/client";
import type { Job } from "../../api/types";
import { Details, label, mutation, Status, useWorkspace } from "./shared";
export default function Tasks() {
  const w = useWorkspace(),
    [detail, setDetail] = useState<Job>(),
    [error, setError] = useState("");
  return (
    <>
      <Alert
        className="section-gap"
        type="info"
        message="任务来自后端持久记录，刷新后可恢复。仅自动读取状态，不自动重试失败任务。"
        description={`最近${w.activity.history_limit}项历史任务及全部执行中任务。离页停止轮询，连续轮询达到上限后请手动刷新。`}
      />
      <Table
        rowKey="job_id"
        dataSource={w.activity.jobs}
        pagination={{ pageSize: 12 }}
        scroll={{ x: 900 }}
        columns={[
          {
            title: "任务 / 尝试",
            render: (_, j) => (
              <>
                <b>{label(j.kind)}</b> · 第{j.attempt}次
                <div className="muted">{j.job_id}</div>
                {j.parent_job_id && (
                  <small>上级 / 前次：{j.parent_job_id}</small>
                )}
              </>
            ),
          },
          {
            title: "状态 / 进度",
            render: (_, j) => (
              <>
                <Status value={j.state} />
                <Details value={j.progress} title="执行进度" />
                {j.error && <p className="error-text">{j.error.message}</p>}
              </>
            ),
          },
          {
            title: "操作",
            render: (_, j) => {
              const owned = j.kind !== "supplement" && !!j.owner_operation_id;
              return (
                <Space>
                  <Button
                    size="small"
                    onClick={async () => {
                      try {
                        setError("");
                        setDetail(await get<Job>(`/jobs/${j.job_id}`));
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    任务记录
                  </Button>
                  {j.kind === "supplement" ? (
                    <Button
                      size="small"
                      onClick={() =>
                        w.operation(
                          j.owner_operation_id ||
                            w.activity.operations.find(
                              (o) => o.job_id === j.job_id,
                            )?.operation_id,
                        )
                      }
                    >
                      补材操作
                    </Button>
                  ) : (
                    <Button
                      size="small"
                      disabled={
                        w.busy ||
                        owned ||
                        !["failed", "interrupted"].includes(j.state)
                      }
                      onClick={() =>
                        void w.mutate(mutation(`/jobs/${j.job_id}/retry`, {}))
                      }
                    >
                      {owned ? "由补材父任务恢复" : "显式重试"}
                    </Button>
                  )}
                </Space>
              );
            },
          },
        ]}
      />
      {error && <Alert type="error" message={error} />}
      <Drawer
        width={760}
        open={!!detail}
        title="持久任务记录"
        onClose={() => setDetail(undefined)}
      >
        {detail && (
          <>
            <Status value={detail.state} />
            <p>{detail.job_id}</p>
            <Details value={detail.progress} title="进度" />
            <Details value={detail.error} title="错误" />
            <Details
              value={detail.output}
              title="输出、覆盖、模式与问题（非业务认证）"
            />
          </>
        )}
      </Drawer>
    </>
  );
}
