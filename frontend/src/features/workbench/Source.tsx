import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Alert, Button, Drawer, Space, Spin, Tabs, Typography } from "antd";
import { get, url } from "../../api/client";
import type { Bag, FileDetail, FileRecord, Ref } from "../../api/types";
import { cleanText, friendlyError, pageLabel, sourceMethod, Status } from "./presentation";

/** 原文抽屉把引用落到真实的文件页，而不是画猜测的高亮。
 * 页码以文件物理页为准，页脚印刷页码只作对照；页图和本页文字是同一页的不同视图。
 * 引用来自段落/表格而没有可靠页码时，明确提示“仅供浏览”，不冒充该段位置。
 */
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
        if (!c.signal.aborted) setError(friendlyError(e));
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
    if (!data || tab !== "text" || !artifacts?.markdown?.available) return;
    const c = new AbortController();
    setMarkdown("");
    setMarkdownError("");
    const query = `?page=${page}${parse ? `&parse_job_id=${encodeURIComponent(parse)}` : ""}`;
    fetch(url(`/files/${data.file.file_id}/markdown${query}`), {
      signal: c.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("这一页的文字暂时读不出来。");
        return response.text();
      })
      .then((text) => {
        if (!c.signal.aborted) setMarkdown(text);
      })
      .catch((e) => {
        if (!c.signal.aborted) setMarkdownError(friendlyError(e));
      });
    return () => c.abort();
  }, [data, tab, page, parse, artifacts?.markdown?.available]);
  const pageBlocks = (data?.detail.blocks || []).filter((b) => b.page_index === page);
  return (
    <Drawer title="查看原文" width={980} open onClose={close}>
      {error ? (
        <Alert type="error" message="原文暂时打不开" description={error} />
      ) : !data ? (
        <div className="source-loading"><Spin /><span>正在读取原件…</span></div>
      ) : (
        <>
          <div className="source-head">
            <div>
              <Typography.Title level={4}>{cleanText(data.file.original_name)}</Typography.Title>
              <Space wrap>
                <Status value={data.file.parse_state} />
                <span>{data.file.page_count ? `共 ${data.file.page_count} 页` : "页数待确认"}</span>
                {printed && <span>原件页脚标注 {printed}</span>}
              </Space>
            </div>
            <Button href={url(`/files/${data.file.file_id}/content`)} target="_blank">
              打开原件
            </Button>
          </div>

          {refValue?.quote && (
            <div className="source-quote">
              <span>引用内容</span>
              <blockquote>{cleanText(refValue.quote)}</blockquote>
            </div>
          )}

          {data.block && !data.block.page_index && (
            <Alert
              type="warning"
              showIcon
              message="这条引用来自段落或表格，没有可靠页码"
              description="下面从文件第 1 页开始浏览，不能把当前页当成这条引用的位置。请结合引用内容和原件核对。"
            />
          )}

          <div className="source-page-nav">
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
              第 {page} 页{data.file.page_count ? ` / 共 ${data.file.page_count} 页` : ""}
              {printed ? ` · 原件页脚标注 ${printed}` : ""}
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
            {refValue && <span className="muted">引用位置：{pageLabel(refValue)}</span>}
          </div>

          <Tabs
            className="section-gap"
            activeKey={tab}
            onChange={setTab}
            items={[
              {
                key: "image",
                label: "本页图片",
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
                      showIcon
                      message="这一页暂时没有可显示的图片"
                      description="图片未生成或读取失败，不代表材料缺失；可以打开原件查看。"
                    />
                  ),
              },
              {
                key: "pdf",
                label: "整份 PDF",
                children: artifacts?.layout_pdf?.available ? (
                  <iframe
                    className="source-pdf"
                    title="原件 PDF"
                    src={
                      url(
                        `/files/${data.file.file_id}/layout-pdf${parse ? `?parse_job_id=${encodeURIComponent(parse)}` : ""}`,
                      ) + `#page=${page}&zoom=page-width`
                    }
                  />
                ) : (
                  <Alert
                    type="info"
                    showIcon
                    message="没有可查看的 PDF 版面"
                    description="图片文件，或这份文件还没有生成 PDF 版面；本页图片仍可查看。"
                  />
                ),
              },
              {
                key: "text",
                label: "本页文字",
                children: !artifacts?.markdown?.available ? (
                  <Alert
                    type="info"
                    showIcon
                    message="这一页没有可显示的文字版本"
                    description="可以查看本页图片或打开原件核对。"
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

          {data.detail.issues.length > 0 && (
            <div className="source-issues">
              {data.detail.issues.map((issue, i) => (
                <p key={i}>{issueText(issue)}</p>
              ))}
            </div>
          )}

          <section className="source-text">
            <h3>这一页读到的文字</h3>
            {pageBlocks.length ? (
              pageBlocks.map((b, i) => (
                <div className="source-block" key={b.block_id || i}>
                  <Status value={b.method} meta={{ label: sourceMethod(b.method), tone: "neutral" }} />
                  <p>{cleanText(b.text) || "（这一段没有可显示的文字）"}</p>
                </div>
              ))
            ) : (
              <p className="muted">这一页没有读出文字，可能只有图片；图片和原件仍可查看。</p>
            )}
          </section>
        </>
      )}
    </Drawer>
  );
}

function issueText(issue: string) {
  const text = cleanText(issue);
  if (/[\u4e00-\u9fa5]/.test(text)) return text;
  return "这一页的识别可能不完整，建议对照原件核对。";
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
