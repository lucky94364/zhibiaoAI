import { createContext, useContext, useState } from "react";
import { Alert, Button, Empty, Space } from "antd";
import { ApiError, intentKey, write } from "../../api/client";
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
import { friendlyError, shortPageLabel } from "./presentation";

export { Status, label, words, type Meta } from "./presentation";

export function Nothing({
  text = "这里还没有内容",
  action,
}: {
  text?: string;
  action?: React.ReactNode;
}) {
  return (
    <Empty
      image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={<span className="empty-text">{text}</span>}
    >
      {action}
    </Empty>
  );
}

/** 来源入口只显示用户能识别的页码，完整引文在抽屉中展示。 */
export function References({
  refs,
  open,
  limit,
  compact,
}: {
  refs?: Ref[];
  open: (ref: Ref) => void;
  limit?: number;
  compact?: boolean;
}) {
  const all = (refs || []).filter((r) => r && r.block_id);
  // 同一页可能出现多个原文块，用户只需要一个到页面的入口，避免重复页码。
  const pages: Ref[] = [];
  const seen = new Set<string>();
  all.forEach((r) => {
    const key = `${r.file_id || ""}|${shortPageLabel(r)}`;
    if (seen.has(key)) return;
    seen.add(key);
    pages.push(r);
  });
  const shown = limit ? pages.slice(0, limit) : pages;
  if (!pages.length) return <span className="muted">没有定位到对应页面</span>;
  const button = (r: Ref, i: number) => (
    <Button
      key={`${r.file_id || ""}-${shortPageLabel(r)}-${i}`}
      size="small"
      className="source-link"
      onClick={() => open(r)}
      title={r.quote ? `查看原文：${r.quote}` : "查看原文"}
    >
      {shortPageLabel(r)}
      {!compact && <span className="source-link-extra"> · 原文</span>}
    </Button>
  );
  return (
    <Space wrap size={[6, 6]}>
      {shown.map(button)}
      {limit != null && pages.length > limit && (
        <details className="more-sources">
          <summary>另有 {pages.length - limit} 处</summary>
          <Space wrap size={[6, 6]} className="more-sources-body">
            {pages.slice(limit).map((r, i) => button(r, i + limit))}
          </Space>
        </details>
      )}
    </Space>
  );
}

export interface WorkspaceData {
  project: Project;
  files: FileRecord[];
  requirements: Requirement[];
  extraction: Bag | null;
  checklist: ChecklistProjection | null;
  board: RequirementBoard | null;
  intake: Bag | null;
  materials: Material[];
  matrix: Matrix;
  activity: Activity;
  capabilities: Capabilities;
}
export interface Workspace extends WorkspaceData {
  refresh: () => Promise<void>;
  mutate: <T>(fn: () => Promise<T>) => Promise<T | undefined>;
  busy: boolean;
  notice?: React.ReactNode;
  source: (ref: Ref) => void;
  operation: (id?: string) => void;
}
export const WorkspaceContext = createContext<Workspace | null>(null);
export function useWorkspace() {
  const value = useContext(WorkspaceContext);
  if (!value) throw Error("工作区未加载");
  return value;
}

/** 提交操作保留原幂等键，但错误提示只给用户可执行的下一步。
 * 409 不自动覆盖，也不假装成功；网络中断时才提供显式重试。
 */
export function useMutation(refresh: () => Promise<void>) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState<Error>(),
    [replay, setReplay] = useState<() => Promise<unknown>>();
  async function mutate<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(undefined);
    setReplay(undefined);
    try {
      const result = await fn();
      await refresh();
      return result;
    } catch (e) {
      const err = e as Error;
      setError(err);
      if (
        err instanceof TypeError ||
        ["TimeoutError", "AbortError"].includes(err.name)
      )
        setReplay(() => fn);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  const conflict = error instanceof ApiError && error.status === 409;
  const notice = error && (
    <Alert
      className="operation-notice"
      type="error"
      showIcon
      message={friendlyError(error)}
      description={
        <div className="operation-notice-body">
          {conflict && (
            <p>
              请先刷新页面，确认最新内容后再提交。你刚才填写的内容不会自动覆盖新版本。
            </p>
          )}
          <Space wrap>
            <Button onClick={() => void refresh()}>刷新当前数据</Button>
            {replay && (
              <Button disabled={busy} onClick={() => void mutate(replay)}>
                重试这次操作
              </Button>
            )}
            <Button type="text" onClick={() => setError(undefined)}>
              关闭提示
            </Button>
          </Space>
        </div>
      }
    />
  );
  return { busy, mutate, notice };
}

export function mutation<T>(path: string, body: unknown, method = "POST") {
  const key = intentKey();
  return () => write<T>(path, body, key, method);
}
