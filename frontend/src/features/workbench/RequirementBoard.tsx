import { useMemo, useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import { useNavigate } from "react-router-dom";
import { url } from "../../api/client";
import type {
  AttentionBoardItem,
  MaterialBoardItem,
} from "../../api/types";
import { mutation, References, useWorkspace } from "./shared";
import { cleanText, Status, userNotes } from "./presentation";

type Kind = "material" | "attention";
type BoardItem = MaterialBoardItem | AttentionBoardItem;
const isMaterial = (item: BoardItem): item is MaterialBoardItem => "catalog_code" in item;

const VERIFICATION_LABEL: Record<string, string> = {
  supported: "已支持",
  partial: "部分支持",
  missing: "缺少证明",
  contradicted: "不满足",
  needs_review: "待复核",
  not_verified: "未核验",
  not_applicable: "不适用",
};

function boardReviewMeta(value: string) {
  if (value === "confirmed") return { label: "已确认", tone: "success" } as const;
  if (value === "stale") return { label: "需重新确认", tone: "warning" } as const;
  return { label: "待复核", tone: "warning" } as const;
}

function stageLabel(stage: MaterialBoardItem["stage"]) {
  return stage === "qualification" ? "资格类" : "商务类";
}

function attentionLabel(kind: AttentionBoardItem["attention_kind"]) {
  return { technical: "技术/方案", procedural: "程序/递交", commercial: "商务/其他" }[kind];
}

function verificationMeta(item: MaterialBoardItem) {
  const status = item.verification?.status || "not_verified";
  const tone = status === "supported" ? "success"
    : ["partial", "missing", "contradicted"].includes(status) ? "warning"
      : status === "needs_review" ? "info" : "neutral";
  return { label: VERIFICATION_LABEL[status] || status, tone } as const;
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "导出没有完成，请稍后重试。";
}

/** Download a server-built snapshot without retrying or inventing local data. */
async function downloadWorkbook(projectId: string, payload: Record<string, unknown>) {
  const response = await fetch(
    url(`/projects/${encodeURIComponent(projectId)}/requirement-board/export`),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body?.error?.message || `导出失败（${response.status}）`);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("content-disposition") || "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const filename = encoded ? decodeURIComponent(encoded) : "要求清单.xlsx";
  const href = window.URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = href;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => window.URL.revokeObjectURL(href), 1000);
}

export default function RequirementBoard({
  kind,
  selected,
  setSelected,
  onShowClauses,
}: {
  kind: Kind;
  selected: React.Key[];
  setSelected: (keys: React.Key[]) => void;
  onShowClauses: () => void;
}) {
  const w = useWorkspace();
  const navigate = useNavigate();
  const board = w.board;
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [stageFilter, setStageFilter] = useState("all");
  const [detail, setDetail] = useState<BoardItem>();
  const [reviewItem, setReviewItem] = useState<BoardItem>();
  const [note, setNote] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");

  const allItems: BoardItem[] = kind === "material"
    ? board?.material_items || []
    : board?.attention_items || [];

  const filtered = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    return allItems.filter((item) => {
      if (statusFilter !== "all" && item.review_state !== statusFilter) return false;
      if (isMaterial(item) && stageFilter !== "all" && item.stage !== stageFilter) return false;
      if (!keyword) return true;
      const text = isMaterial(item)
        ? [item.title, item.standard_content, item.project_content, item.evidence_required.join(" ")]
        : [item.title, item.content, item.category, item.requirement_domain];
      return text.join(" ").toLowerCase().includes(keyword);
    });
  }, [allItems, kind, query, stageFilter, statusFilter]);

  const selectedItems = allItems.filter((item) => selected.includes(item.item_key));
  const canVerify = kind === "material"
    && selectedItems.length > 0
    && selectedItems.every((item) => item.review_state === "confirmed");

  async function submitReview(decision: "confirm" | "request_changes") {
    if (!reviewItem) return;
    if (decision === "request_changes" && !note.trim()) {
      setReviewError("请说明需要修改什么，方便后续核对。");
      return;
    }
    const result = await w.mutate(
      mutation(`/projects/${w.project.project_id}/reviews/batch`, {
        requirement_ids: reviewItem.requirement_ids,
        expected_input_revision: w.project.input_revision,
        decision,
        note: note.trim(),
      }),
    );
    if (result) {
      setReviewItem(undefined);
      setNote("");
      setReviewError("");
    }
  }

  async function verifySelected() {
    if (!selectedItems.length || !canVerify) return;
    const requirementIds = Array.from(
      new Set(selectedItems.flatMap((item) => item.requirement_ids)),
    );
    const result = await w.mutate(
      mutation(`/projects/${w.project.project_id}/verifications`, {
        requirement_ids: requirementIds,
        expected_input_revision: w.project.input_revision,
      }),
    );
    if (result) {
      setSelected([]);
      navigate(`/projects/${w.project.project_id}/checks`);
    }
  }

  async function exportItems(all: boolean) {
    setExportError("");
    setExporting(true);
    try {
      const materialKeys = kind === "material" && !all ? selected.map(String) : [];
      const attentionKeys = kind === "attention" && !all ? selected.map(String) : [];
      await downloadWorkbook(w.project.project_id, {
        all_items: all,
        material_keys: materialKeys,
        attention_keys: attentionKeys,
      });
    } catch (error) {
      setExportError(errorText(error));
    } finally {
      setExporting(false);
    }
  }

  function beginReview(item: BoardItem) {
    setDetail(undefined);
    setReviewItem(item);
    setNote("");
    setReviewError("");
  }

  const materialColumns = [
    {
      title: "审查项",
      width: 260,
      render: (_: unknown, item: MaterialBoardItem) => (
        <div className="requirement-cell">
          <button className="link-title" onClick={() => setDetail(item)}>
            {cleanText(item.title) || "未命名审查项"}
          </button>
          <div className="mini-tags">
            <Tag bordered={false} className="mini-tag">{item.catalog_code}</Tag>
            <Tag bordered={false} className="mini-tag">{stageLabel(item.stage)}</Tag>
            <Tag bordered={false} className="mini-tag">关联 {item.requirement_ids.length} 条要求</Tag>
            <Status value={item.review_state} meta={boardReviewMeta(item.review_state)} />
          </div>
          <References refs={item.source_refs} open={w.source} limit={2} compact />
        </div>
      ),
    },
    {
      title: "本项目要求",
      width: 330,
      render: (_: unknown, item: MaterialBoardItem) => (
        <div className="board-content">
          <p>{cleanText(item.project_content) || "未拆分出具体条件，请以原文为准。"}</p>
          {userNotes(item.questions).length > 0 && (
            <span className="tiny-warning">{userNotes(item.questions).length} 处疑问待确认</span>
          )}
        </div>
      ),
    },
    {
      title: "需准备材料",
      width: 260,
      render: (_: unknown, item: MaterialBoardItem) => (
        <div className="tag-line">
          {item.evidence_required.length
            ? item.evidence_required.map((value) => (
              <Tag bordered={false} className="soft-tag" key={value}>{cleanText(value)}</Tag>
            ))
            : <span className="muted">按原文判断</span>}
        </div>
      ),
    },
    {
      title: "核验",
      width: 110,
      render: (_: unknown, item: MaterialBoardItem) => {
        const meta = verificationMeta(item);
        return <Status value={item.verification?.status} meta={meta} />;
      },
    },
    {
      title: "操作",
      width: 130,
      render: (_: unknown, item: MaterialBoardItem) => (
        <Space size={4}>
          <Button size="small" onClick={() => setDetail(item)}>查看</Button>
          <Button
            size="small"
            type="link"
            disabled={w.busy || item.review_state === "stale"}
            onClick={() => beginReview(item)}
          >
            {item.review_state === "confirmed" ? "重新确认" : "确认"}
          </Button>
        </Space>
      ),
    },
  ];

  const attentionColumns = [
    {
      title: "事项",
      width: 300,
      render: (_: unknown, item: AttentionBoardItem) => (
        <div className="requirement-cell">
          <button className="link-title" onClick={() => setDetail(item)}>
            {cleanText(item.title) || "未命名事项"}
          </button>
          <div className="mini-tags">
            <Tag bordered={false} className="mini-tag">{attentionLabel(item.attention_kind)}</Tag>
            <Status value={item.review_state} meta={boardReviewMeta(item.review_state)} />
          </div>
          <References refs={item.source_refs} open={w.source} limit={2} compact />
        </div>
      ),
    },
    {
      title: "本项目要求",
      width: 520,
      render: (_: unknown, item: AttentionBoardItem) => (
        <div className="board-content">
          <p>{cleanText(item.content) || "未拆分出具体条件，请以原文为准。"}</p>
          {userNotes(item.questions).length > 0 && (
            <span className="tiny-warning">{userNotes(item.questions).length} 处疑问待确认</span>
          )}
        </div>
      ),
    },
    {
      title: "操作",
      width: 140,
      render: (_: unknown, item: AttentionBoardItem) => (
        <Space size={4}>
          <Button size="small" onClick={() => setDetail(item)}>查看</Button>
          <Button
            size="small"
            type="link"
            disabled={w.busy || item.review_state === "stale"}
            onClick={() => beginReview(item)}
          >
            {item.review_state === "confirmed" ? "重新确认" : "确认"}
          </Button>
        </Space>
      ),
    },
  ];

  if (!board) {
    return (
      <div className="soft-note">
        <span className="soft-note-mark">i</span>
        <p>两类要求投影尚未加载。请刷新页面；如果后端仍是旧版本，请先更新服务。</p>
      </div>
    );
  }

  return (
    <div className="board-view">
      <div className="soft-note board-intro">
        <span className="soft-note-mark">i</span>
        <p>
          {kind === "material"
            ? "材料核验要求来自固定通用目录，只有在本招标原文中匹配到对应内容才显示。一个审查项可能对应多条原文要求，确认会一并确认这些关联要求；确认只表示你认可这些条款，不表示材料已经满足。"
            : "这里保留没有归入材料核验目录的其他要求，供投标编制和内部交底使用。确认只表示你认可这条要求，不表示已经响应或满足。"}
        </p>
      </div>

      <div className="board-toolbar">
        <div className="board-toolbar-meta">
          <strong>{allItems.length}</strong>
          <span>{kind === "material" ? "项材料审查" : "条注意事项"}</span>
          {selected.length > 0 && <em>已选 {selected.length}</em>}
        </div>
        <Space wrap>
          {kind === "material" && (
            <Button
              type="primary"
              disabled={!canVerify || w.busy}
              onClick={() => void verifySelected()}
            >
              核验已选
            </Button>
          )}
          <Button
            disabled={!selected.length || exporting}
            loading={exporting}
            onClick={() => void exportItems(false)}
          >
            导出已选
          </Button>
          <Button
            disabled={!allItems.length || exporting}
            loading={exporting}
            onClick={() => void exportItems(true)}
          >
            导出全部
          </Button>
        </Space>
      </div>

      {kind === "material" && selected.length > 0 && !canVerify && (
        <p className="board-hint">核验只提交已确认的审查项；请先确认整行关联的全部要求。</p>
      )}
      {exportError && (
        <Alert
          type="error"
          showIcon
          closable
          message="导出没有完成"
          description={exportError}
          onClose={() => setExportError("")}
        />
      )}

      <div className="filter-bar board-filter">
        <Input.Search
          allowClear
          placeholder={kind === "material" ? "搜索审查项、项目要求或材料" : "搜索事项或项目要求"}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="search-input"
        />
        <Select
          value={statusFilter}
          onChange={setStatusFilter}
          options={[
            { value: "all", label: "全部复核状态" },
            { value: "pending", label: "待复核" },
            { value: "confirmed", label: "已确认" },
            { value: "stale", label: "需重新确认" },
          ]}
        />
        {kind === "material" && (
          <Select
            value={stageFilter}
            onChange={setStageFilter}
            options={[
              { value: "all", label: "全部阶段" },
              { value: "qualification", label: "资格类" },
              { value: "commercial", label: "商务类" },
            ]}
          />
        )}
        <span className="filter-count">共 {filtered.length} 项</span>
      </div>

      <Table
        rowKey="item_key"
        className="clause-table board-table"
        dataSource={filtered}
        scroll={{ x: kind === "material" ? 1090 : 960 }}
        rowSelection={{
          selectedRowKeys: selected,
          onChange: setSelected,
          preserveSelectedRowKeys: true,
        }}
        pagination={{
          pageSize: 10,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 项`,
        }}
        columns={(kind === "material" ? materialColumns : attentionColumns) as never}
        locale={{ emptyText: kind === "material" ? "本招标原文没有匹配到通用材料审查项" : "没有未归入材料核验的要求" }}
      />

      <div className="board-foot">
        <span>
          目录版本 {board.catalog_version} · 项目内共 {board.summary.requirements_total} 条已发布要求
        </span>
        <Button type="link" onClick={onShowClauses}>查看 AI 提取的原始要求（追溯用）</Button>
      </div>

      <Drawer
        width={680}
        open={!!detail}
        onClose={() => setDetail(undefined)}
        title={detail ? cleanText(detail.title) : "要求详情"}
        className="detail-drawer"
      >
        {detail && (
          <div className="detail-content">
            <div className="mini-tags">
              {isMaterial(detail) ? (
                <>
                  <Tag bordered={false} className="mini-tag">{detail.catalog_code}</Tag>
                  <Tag bordered={false} className="mini-tag">{stageLabel(detail.stage)}</Tag>
                </>
              ) : (
                <Tag bordered={false} className="mini-tag">{attentionLabel(detail.attention_kind)}</Tag>
              )}
              <Status value={detail.review_state} meta={boardReviewMeta(detail.review_state)} />
            </div>

            {isMaterial(detail) ? (
              <>
                <section className="detail-section">
                  <h3>通用要求</h3>
                  <p>{cleanText(detail.standard_content)}</p>
                </section>
                <section className="detail-section">
                  <h3>本项目要求</h3>
                  <p>{cleanText(detail.project_content) || "未拆分出具体条件，请以原文为准。"}</p>
                </section>
                <section className="detail-section">
                  <h3>需准备材料</h3>
                  <div className="tag-line">
                    {detail.evidence_required.length
                      ? detail.evidence_required.map((value) => (
                        <Tag bordered={false} className="soft-tag" key={value}>{cleanText(value)}</Tag>
                      ))
                      : <span className="muted">按原文判断</span>}
                  </div>
                </section>
                <section className="detail-section">
                  <h3>核验状态</h3>
                  <Status value={detail.verification?.status} meta={verificationMeta(detail)} />
                  <p className="muted">{detail.verification?.note || "尚未形成当前核验结果。"}</p>
                </section>
              </>
            ) : (
              <section className="detail-section">
                <h3>本项目要求</h3>
                <p>{cleanText(detail.content) || "未拆分出具体条件，请以原文为准。"}</p>
              </section>
            )}

            <section className="detail-section">
              <h3>需要确认的地方</h3>
              {userNotes(detail.questions).length ? (
                <ul className="plain-list warning-list">
                  {userNotes(detail.questions).map((item, index) => (
                    <li key={`${detail.item_key}-q-${index}`}>{item}</li>
                  ))}
                </ul>
              ) : <p className="muted">没有记录疑问。</p>}
            </section>

            <section className="detail-section">
              <h3>招标原文</h3>
              {detail.source_refs.length ? (
                detail.source_refs.slice(0, 3).map((ref, index) => (
                  <div className="quote-block" key={`${ref.block_id}-${index}`}>
                    <blockquote>{cleanText(ref.quote) || "原文摘录为空"}</blockquote>
                    <References refs={[ref]} open={w.source} compact />
                  </div>
                ))
              ) : <p className="muted">这条要求没有可定位的原文来源，请谨慎使用。</p>}
            </section>

            <div className="drawer-actions">
              <Button onClick={() => setDetail(undefined)}>关闭</Button>
              <Button
                type="primary"
                disabled={w.busy || detail.review_state === "stale"}
                onClick={() => beginReview(detail)}
              >
                {detail.review_state === "confirmed" ? "重新确认" : "确认这条"}
              </Button>
            </div>
          </div>
        )}
      </Drawer>

      <Modal
        title={reviewItem?.review_state === "confirmed" ? "重新确认这项要求" : "确认这项要求"}
        open={!!reviewItem}
        onCancel={() => setReviewItem(undefined)}
        footer={null}
        width={600}
        destroyOnHidden
      >
        {reviewItem && (
          <div className="review-modal">
            <h3>{cleanText(reviewItem.title)}</h3>
            <div className="mini-tags">
              {isMaterial(reviewItem)
                ? <Tag bordered={false} className="mini-tag">{reviewItem.catalog_code}</Tag>
                : <Tag bordered={false} className="mini-tag">{attentionLabel(reviewItem.attention_kind)}</Tag>}
              <Status value={reviewItem.review_state} meta={boardReviewMeta(reviewItem.review_state)} />
              <Tag bordered={false} className="mini-tag">关联 {reviewItem.requirement_ids.length} 条要求</Tag>
            </div>
            <p className="review-help">
              确认表示你认可这条要求的文字和归类；它不会改变材料核验结论，也不表示这项要求已经满足。
              {isMaterial(reviewItem) ? " 材料核验仍以实际材料为准。" : " 这类事项不进入材料核验。"}
            </p>
            <label className="field-label" htmlFor="board-review-note">备注</label>
            <Input.TextArea
              id="board-review-note"
              rows={3}
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
                setReviewError("");
              }}
              placeholder="可选。若需要修改，请说明原因和修改建议。"
            />
            {reviewError && <p className="form-error">{reviewError}</p>}
            <div className="review-actions">
              <Button onClick={() => setReviewItem(undefined)}>取消</Button>
              <Button onClick={() => void submitReview("request_changes")} loading={w.busy}>
                记录需要修改
              </Button>
              <Button type="primary" onClick={() => void submitReview("confirm")} loading={w.busy}>
                确认这项要求
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
