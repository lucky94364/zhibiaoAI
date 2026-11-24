import { useEffect, useState } from "react";
import { Alert, Button, Drawer, Space, Spin, Typography } from "antd";
import { get, url } from "../../api/client";
import type { Bag, FileDetail, FileRecord, Ref } from "../../api/types";
import { Details, label, Status } from "./shared";
/** Resolve block IDs on the backend. The citation's parse/page remains pinned
 * even when a file is superseded; never use demo rectangles or guessed pages. */
export default function Source({
  pid,
  refValue,
  file,
  close,
}: {
  pid: string;
  refValue?: Ref;
  file?: FileRecord;
  close: () => void;
}) {
  const [data, setData] = useState<{
      file: FileRecord;
      block?: Bag;
      detail: FileDetail;
    }>(),
    [error, setError] = useState(""),
    [page, setPage] = useState(1),
    [imageError, setImageError] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    setData(undefined);
    setError("");
    setImageError(false);
    async function load() {
      try {
        let f = file,
          b: Bag | undefined;
        if (refValue) {
          const resolved = await get<{ file: FileRecord; block: Bag }>(
            `/projects/${pid}/sources/${encodeURIComponent(refValue.block_id)}`,
            c.signal,
          );
          f = resolved.file;
          b = resolved.block;
        }
        if (!f) return;
        const d = await get<FileDetail>(
          `/files/${f.file_id}${b?.parse_job_id ? `?parse_job_id=${encodeURIComponent(b.parse_job_id)}` : ""}`,
          c.signal,
        );
        if (c.signal.aborted) return;
        setData({ file: f, block: b, detail: d });
        setPage(b?.page_index || d.page_manifest[0]?.page_index || 1);
      } catch (e) {
        if (!c.signal.aborted) setError((e as Error).message);
      }
    }
    void load();
    return () => c.abort();
  }, [pid, refValue, file]);
  const parse = data?.block?.parse_job_id || data?.file.current_parse_job_id;
  const asset = data?.detail.visual_assets.find((a) => a.page_index === page);
  return (
    <Drawer title="来源与原页" width={940} open onClose={close}>
      {error ? (
        <Alert type="error" message="来源未能加载" description={error} />
      ) : !data ? (
        <Spin />
      ) : (
        <>
          <Typography.Title level={4}>
            {data.file.original_name}
          </Typography.Title>
          <Space wrap>
            <Status value={data.file.active_state} />
            <span>文件版本 {data.file.version_no}</span>
            <span>解析 {parse || "未处理"}</span>
            <Button
              href={url(`/files/${data.file.file_id}/content`)}
              target="_blank"
            >
              查看原件
            </Button>
          </Space>
          {data.block && !data.block.page_index && <Alert type="warning" message="此原生引用没有可靠页码" description="下方页面仅供浏览，不能视为该段落的位置。请按摘录与原生段落/表格锚点核对；不显示猜测高亮。" />}
          <Alert
            className="section-gap"
            type="info"
            message={
              data.block
                ? `${label(data.block.method)} · ${data.block.page_index ? `实际第 ${data.block.page_index} 页` : "原生段落/表格，尚无可靠页码"}`
                : "文件预览"
            }
            description="按真实页码定位。未绘制坐标高亮；视觉观察、OCR 与原生文字分别标注，不推断原件真实性。"
          />
          {refValue && <blockquote>{refValue.quote}</blockquote>}
          {data.block && (
            <Details value={data.block} title="本条来源、方法与坐标" />
          )}
          <Space className="section-gap">
            <Button
              disabled={page <= 1}
              onClick={() => {
                setPage(page - 1);
                setImageError(false);
              }}
            >
              上一页
            </Button>
            <span>
              实际第 {page} / {data.file.page_count ?? "?"} 页
            </span>
            <Button
              disabled={page >= (data.file.page_count || 1)}
              onClick={() => {
                setPage(page + 1);
                setImageError(false);
              }}
            >
              下一页
            </Button>
          </Space>
          {asset && !imageError ? (
            <img
              className="source-image"
              alt={`原件第${page}页`}
              src={url(
                `/files/${data.file.file_id}/pages/${page}${parse ? `?parse_job_id=${encodeURIComponent(parse)}` : ""}`,
              )}
              onError={() => setImageError(true)}
            />
          ) : (
            <Alert
              type="warning"
              message="本页图像未准备或不可读取；不能解释为材料缺失"
            />
          )}
          <Details
            value={data.detail.page_manifest.filter(
              (p) => p.page_index === page,
            )}
            title="本页图像 / OCR / 解析清单"
          />
          {data.detail.issues.map((issue, i) => (
            <Alert key={i} type="warning" message={issue} />
          ))}
          <Typography.Title level={5}>本页原文与观察</Typography.Title>
          {data.detail.blocks
            .filter((b) => b.page_index === page)
            .map((b) => (
              <div className="source-block" key={b.block_id}>
                <Status value={b.method} />
                <code>{b.block_id}</code>
                <p>{b.text}</p>
              </div>
            ))}
        </>
      )}
    </Drawer>
  );
}
