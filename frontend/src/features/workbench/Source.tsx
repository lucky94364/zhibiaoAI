import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Alert, Button, Drawer, Space, Spin, Tabs, Typography } from "antd";
import { get, url } from "../../api/client";
import type { Bag, FileDetail, FileRecord, Ref } from "../../api/types";
import { Details, label, Status } from "./shared";

/** Resolve block IDs on the backend. The citation's parse/page remains pinned
 * even when a file is superseded; never use demo rectangles or guessed pages.
 * The PDF is the frozen layout referenced by page_index; the page image and
 * page Markdown are alternative views of the same physical page. */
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
    [imageError, setImageError] = useState(false),
    [tab, setTab] = useState("image"),
    [markdown, setMarkdown] = useState(""),
    [markdownError, setMarkdownError] = useState("");
  useEffect(() => {
    const c = new AbortController();
    setData(undefined);
    setError("");
    setImageError(false);
    setTab("image");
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
  const artifacts = data?.detail.artifacts;
  const markdownPage = artifacts?.markdown_pages?.find(
    (item) => item.page_index === page,
  );
  const printed =
    data?.block?.printed_page_label || markdownPage?.printed_page_label;
  useEffect(() => {
    if (!data || tab !== "markdown" || !artifacts?.markdown?.available) return;
    const c = new AbortController();
    setMarkdown("");
    setMarkdownError("");
    const query = `?page=${page}${parse ? `&parse_job_id=${encodeURIComponent(parse)}` : ""}`;
    fetch(url(`/files/${data.file.file_id}/markdown${query}`), {
      signal: c.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Markdown 读取失败（${response.status}）`);
        return response.text();
      })
      .then((text) => {
        if (!c.signal.aborted) setMarkdown(text);
      })
      .catch((e) => {
        if (!c.signal.aborted) setMarkdownError((e as Error).message);
      });
    return () => c.abort();
  }, [data, tab, page, parse, artifacts?.markdown?.available]);
  return (
    <Drawer title="来源与原页" width={980} open onClose={close}>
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
            {data.file.layout_available && <span>已绑定冻结 PDF</span>}
            {artifacts?.converter?.name && (
              <span>
                版面 {artifacts.converter.name}
                {artifacts.converter.version ? ` ${artifacts.converter.version}` : ""}
              </span>
            )}
            <Button
              href={url(`/files/${data.file.file_id}/content`)}
              target="_blank"
            >
              查看原件
            </Button>
            {artifacts?.markdown?.available && (
              <Button
                href={url(
                  `/files/${data.file.file_id}/markdown${parse ? `?parse_job_id=${encodeURIComponent(parse)}` : ""}`,
                )}
                target="_blank"
              >
                下载 Markdown
              </Button>
            )}
            {artifacts?.layout_pdf?.available && (
              <Button
                href={url(
                  `/files/${data.file.file_id}/layout-pdf${parse ? `?parse_job_id=${encodeURIComponent(parse)}` : ""}`,
                )}
                target="_blank"
              >
                打开冻结 PDF
              </Button>
            )}
          </Space>
          {data.block && !data.block.page_index && <Alert type="warning" message="此原生引用没有可靠页码" description="下方页面仅供浏览，不能视为该段落的位置。请按摘录与原生段落/表格锚点核对；不显示猜测高亮。请重新解析为按页 Markdown 后再用于招标提取。" />}
          <Alert
            className="section-gap"
            type="info"
            message={
              data.block
                ? `${label(data.block.method)} · ${data.block.page_index ? `实际第 ${data.block.page_index} 页${printed ? ` · 页脚原印 ${printed}` : ""}` : "原生段落/表格，尚无可靠页码"}`
                : "文件预览"
            }
            description="页码以冻结 PDF 物理页为准；页脚原印只作对照。未绘制坐标高亮；视觉观察、OCR 与原生文字分别标注，不推断原件真实性。"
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
              {printed ? ` · 页脚原印 ${printed}` : ""}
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
          <Tabs
            className="section-gap"
            activeKey={tab}
            onChange={setTab}
            items={[
              {
                key: "image",
                label: "页图",
                children:
                  asset && !imageError ? (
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
                  ),
              },
              {
                key: "pdf",
                label: "冻结 PDF",
                children: artifacts?.layout_pdf?.available ? (
                  <iframe
                    className="source-pdf"
                    title={`冻结PDF第${page}页`}
                    src={
                      url(
                        `/files/${data.file.file_id}/layout-pdf${parse ? `?parse_job_id=${encodeURIComponent(parse)}` : ""}`,
                      ) + `#page=${page}&zoom=page-width`
                    }
                  />
                ) : (
                  <Alert
                    type="info"
                    message="没有冻结 PDF"
                    description="图片文件或旧解析没有版面 PDF；页图仍可查看。Word 文件请补充配套 PDF 后重新解析。"
                  />
                ),
              },
              {
                key: "markdown",
                label: "本页 Markdown",
                children: !artifacts?.markdown?.available ? (
                  <Alert
                    type="info"
                    message="本页没有按页 Markdown"
                    description="旧解析或解析失败时只保留原文；新 Word/PDF 解析会生成逐页 Markdown。"
                  />
                ) : markdownError ? (
                  <Alert type="error" message={markdownError} />
                ) : markdown ? (
                  <MarkdownView text={markdown} />
                ) : (
                  <Spin />
                ),
              },
            ]}
          />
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

/** Minimal, deliberately small Markdown renderer. It never injects HTML and
 * only needs the headings/tables/paragraphs produced by the page parser. */
function MarkdownView({ text }: { text: string }) {
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/);
  if (lines[0]?.trim() === "---") {
    const end = lines.findIndex((line, index) => index > 0 && line.trim() === "---");
    if (end > 0) lines.splice(0, end + 1);
  }
  const out: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim() || line.startsWith("<!--")) {
      index++;
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      const level = Math.min(6, heading[1].length);
      out.push(
        <Typography.Title key={out.length} level={level as 1 | 2 | 3 | 4 | 5}>
          {heading[2]}
        </Typography.Title>,
      );
      index++;
      continue;
    }
    if (line.startsWith(">")) {
      out.push(<blockquote key={out.length}>{line.replace(/^>\s?/, "")}</blockquote>);
      index++;
      continue;
    }
    if (line.trim().startsWith("|")) {
      const rows: string[] = [];
      while (index < lines.length && lines[index].trim().startsWith("|")) {
        rows.push(lines[index++]);
      }
      out.push(<MarkdownTable key={out.length} rows={rows} />);
      continue;
    }
    const paragraph: string[] = [];
    while (
      index < lines.length &&
      lines[index].trim() &&
      !lines[index].startsWith("#") &&
      !lines[index].startsWith(">") &&
      !lines[index].trim().startsWith("|") &&
      !lines[index].startsWith("<!--")
    ) {
      paragraph.push(lines[index++]);
    }
    out.push(<p key={out.length}>{paragraph.join(" ")}</p>);
  }
  return <div className="source-markdown">{out}</div>;
}

/** Parser tables encode in-cell line breaks as <br>; render them as breaks,
 * not as literal angle brackets. Text is React-escaped, never HTML-injected. */
function cellLines(value: string) {
  return value.split(/<br\s*\/?>/i).map((part, index) => (
    <span key={index}>
      {index > 0 && <br />}
      {part}
    </span>
  ));
}

function MarkdownTable({ rows }: { rows: string[] }) {
  const cells = (row: string) =>
    row
      .replace(/^\s*\|/, "")
      .replace(/\|\s*$/, "")
      .split(/(?<!\\)\|/)
      .map((cell) => cell.replace(/\\\|/g, "|").trim());
  const body = rows
    .filter((row) => !/^\s*\|[\s:|-]+\|\s*$/.test(row))
    .map(cells);
  if (!body.length) return null;
  const [head, ...rest] = body;
  return (
    <table>
      <thead>
        <tr>{head.map((cell, i) => <th key={i}>{cellLines(cell)}</th>)}</tr>
      </thead>
      <tbody>
        {rest.map((row, r) => (
          <tr key={r}>
            {row.map((cell, i) => (
              <td key={i}>{cellLines(cell)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
