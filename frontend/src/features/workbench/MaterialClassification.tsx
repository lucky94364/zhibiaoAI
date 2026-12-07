import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Tag } from "antd";
import { get } from "../../api/client";
import type {
  ClassifiedMaterialNode,
  ChecklistItemCoverage,
  CoverageState,
  MaterialClassificationPreview,
  MaterialBucket,
} from "../../api/types";
import { useWorkspace } from "./shared";
import {
  checkStatus,
  cleanText,
  friendlyError,
  label,
  materialType,
  Status,
} from "./presentation";

const coverageText: Record<CoverageState, string> = {
  linked: "有相关材料",
  missing: "暂无直接材料",
  not_applicable: "不适用",
};

function MaterialNodes({ materials }: { materials: ClassifiedMaterialNode[] }) {
  return (
    <div className="node-list">
      {materials.map((material) => (
        <div className="node-card" key={material.material_id}>
          <div>
            <strong>{cleanText(material.title)}</strong>
            <span>
              {materialType(material.material_type)}
              {material.relation_kind !== "atomic" ? ` · ${label(material.relation_kind)}` : ""}
            </span>
          </div>
          <div className="node-counts">
            <span>
              {material.member_count > 1 ? `${material.member_count} 份材料 · ` : ""}
              {material.file_count} 个文件
            </span>
            <span>{material.fact_count > 0 ? `${material.fact_count} 项信息` : "暂无可核对信息"}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

/** 材料对照只回答“这个审查项手头有哪些相关材料”。
 * 它不是核验结论：有候选不等于满足，没有候选也不等于确认缺失。
 */
export default function MaterialClassification() {
  const w = useWorkspace();
  const pid = w.project.project_id;
  const [data, setData] = useState<MaterialClassificationPreview>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError("");
      try {
        const result = await get<MaterialClassificationPreview>(
          `/projects/${encodeURIComponent(pid)}/material-classification`,
          signal,
        );
        if (!signal?.aborted) setData(result);
      } catch (e) {
        if (!signal?.aborted) setError(friendlyError(e));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [pid],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load, w.project.input_revision]);

  if (loading && !data) {
    return (
      <div className="workspace-loading">
        <span className="loading-orbit" />
        <strong>正在整理材料对照</strong>
        <span>把审查项和相关材料放在一起…</span>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="page-state">
        <span className="page-state-mark">!</span>
        <h1>材料对照暂时打不开</h1>
        <p>{error}</p>
        <Button type="primary" onClick={() => void load()}>重新读取</Button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="empty-panel">
        <h3>暂无可显示的材料对照</h3>
        <p>先完成招标要求提取和材料识别，这里会自动整理。</p>
      </div>
    );
  }

  const materialMap = new Map(w.materials.map((m) => [m.material_id, m]));
  const unclassified = data.unclassified_material_ids
    .map((id) => materialMap.get(id)?.title)
    .filter(Boolean);

  return (
    <div className="classification-page">
      <div className="page-head">
        <div>
          <span className="eyebrow">材料对照</span>
          <h1>每个审查项，手头有哪些材料</h1>
          <p>按核验清单项查看相关材料，提前发现“可能缺什么”；这里不判断是否满足要求。</p>
        </div>
        <Button onClick={() => void load()} loading={loading}>刷新对照</Button>
      </div>

      <div className="summary-strip">
        <SummaryPill value={data.summary.items} label="审查项" />
        <SummaryPill value={data.summary.linked_items} label="有相关材料" tone="success" />
        <SummaryPill value={data.summary.missing_items} label="暂无直接材料" tone={data.summary.missing_items ? "warning" : undefined} />
        <SummaryPill value={data.summary.not_applicable_items} label="不适用" />
      </div>

      <div className="soft-note">
        <span className="soft-note-mark">i</span>
        <p>
          “有相关材料”只表示材料看起来对应这个审查项，是否支持仍要看核验结果；
          “暂无直接材料”可能是还没上传、还没识别出来，或材料没有归组，不能直接当成缺失。
        </p>
      </div>

      {error && <Alert type="warning" showIcon message="刷新没有成功，下面保留上一次读取的对照" description={error} />}

      <section className="mapping-section">
        <div className="section-head">
          <div>
            <h2>按审查项对照</h2>
            <p>
              {data.summary.current_materials} 份当前材料，可归为 {data.summary.represented_nodes} 组；
              没有对应到审查项的材料单独列在下方。
            </p>
          </div>
        </div>
        <div className="mapping-list">
          {data.items.map((item: ChecklistItemCoverage) => (
            <article className="mapping-card" key={item.checklist_item_key}>
              <div className="mapping-head">
                <div>
                  <span className="item-no">{item.item_no}</span>
                  <h3>{cleanText(item.title)}</h3>
                </div>
                <div className="mapping-tags">
                  <Tag bordered={false} className="mini-tag">{label(item.stage)}</Tag>
                  <Status value={item.status} meta={checkStatus(item.status)} />
                  <Tag
                    bordered={false}
                    className={`mini-tag ${item.coverage_state === "missing" ? "is-warning" : item.coverage_state === "linked" ? "is-success" : "is-muted"}`}
                  >
                    {coverageText[item.coverage_state]}
                  </Tag>
                </div>
              </div>
              {item.evidence_required.length > 0 && (
                <p className="mapping-evidence">
                  <b>通常需要</b>
                  {item.evidence_required.map(cleanText).join("；")}
                </p>
              )}
              {item.note && <p className="mapping-note">{cleanText(item.note)}</p>}
              {item.materials.length ? (
                <>
                  <MaterialNodes materials={item.materials.slice(0, 3)} />
                  {item.materials.length > 3 && (
                    <details className="more-nodes">
                      <summary>另外 {item.materials.length - 3} 份相关材料</summary>
                      <MaterialNodes materials={item.materials.slice(3)} />
                    </details>
                  )}
                </>
              ) : (
                <p className="mapping-empty">
                  {item.coverage_state === "not_applicable"
                    ? "这一项不适用，不需要准备材料。"
                    : "还没有找到直接对应的材料。可以先去上传原件，或检查材料是否已经识别和归组。"}
                </p>
              )}
            </article>
          ))}
          {!data.items.length && (
            <div className="empty-panel compact">
              <h3>还没有可对照的审查项</h3>
              <p>先完成招标要求提取。</p>
            </div>
          )}
        </div>
      </section>

      {data.other_buckets.map((bucket: MaterialBucket) => (
        <section className="other-section" key={bucket.bucket_key}>
          <div className="section-head">
            <div>
              <h2>{cleanText(bucket.title)}</h2>
              <p>{cleanText(bucket.note)}</p>
            </div>
            <span className="count-pill">{bucket.materials.length} 个节点</span>
          </div>
          <MaterialNodes materials={bucket.materials} />
        </section>
      ))}

      {data.unclassified_material_ids.length > 0 && (
        <section className="other-section">
          <div className="section-head">
            <div>
              <h2>还没归入对照的材料</h2>
              <p>这些材料暂时没有和具体审查项建立联系，不代表无用或不合格。</p>
            </div>
            <span className="count-pill">{data.unclassified_material_ids.length} 项</span>
          </div>
          <div className="tag-line">
            {unclassified.map((title) => (
              <Tag bordered={false} className="soft-tag" key={title}>{cleanText(title)}</Tag>
            ))}
            {unclassified.length < data.unclassified_material_ids.length && (
              <span className="muted">另有 {data.unclassified_material_ids.length - unclassified.length} 项未显示名称</span>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function SummaryPill({ value, label: text, tone }: { value: number; label: string; tone?: string }) {
  return (
    <div className={`summary-pill${tone ? ` is-${tone}` : ""}`}>
      <strong>{value}</strong>
      <span>{text}</span>
    </div>
  );
}
