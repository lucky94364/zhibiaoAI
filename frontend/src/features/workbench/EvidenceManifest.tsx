import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Tag } from "antd";
import { get } from "../../api/client";
import type {
  EvidenceManifestPreview,
  ResolvedManifestInstance,
  ResolvedManifestMaterial,
} from "../../api/types";
import { useWorkspace } from "./shared";
import {
  cleanText,
  friendlyError,
  label,
  materialStatus,
  Status,
} from "./presentation";

const roleText: Record<string, string> = {
  contract: "合同",
  invoice: "发票",
  acceptance: "验收报告",
  announcement: "中标 / 成交公告",
  certificate: "证书",
  query: "查询结果",
  supporting: "辅助材料",
  other: "其他材料",
};
const roleLabel = (value: string) => roleText[value] || label(value);

/** 业绩证据页只组织“近三年同类业绩”这一清单项的证明材料。
 * 它帮助看清一个业绩项目下合同、发票、验收和公告是否齐全，不给出资格结论。
 */
export default function EvidenceManifest() {
  const w = useWorkspace();
  const pid = w.project.project_id;
  const [data, setData] = useState<EvidenceManifestPreview>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError("");
      try {
        const result = await get<EvidenceManifestPreview>(
          `/projects/${encodeURIComponent(pid)}/evidence-manifest/c02`,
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
        <strong>正在整理业绩证据</strong>
        <span>按业绩项目归集合同、发票、验收和公告…</span>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="page-state">
        <span className="page-state-mark">!</span>
        <h1>业绩证据暂时打不开</h1>
        <p>{error}</p>
        <Button type="primary" onClick={() => void load()}>重新读取</Button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="empty-panel">
        <h3>暂无可显示的业绩证据</h3>
        <p>先上传并识别近三年同类项目的合同、发票或验收材料。</p>
      </div>
    );
  }

  const summary = data.summary;
  const quantity = data.manifest.quantity;
  const scoreText =
    quantity.score_each != null && quantity.score_max != null
      ? `每个项目 ${quantity.score_each} 分，最高 ${quantity.score_max} 分`
      : "分值以招标原文为准";
  const missingTotal = summary.missing_required_roles;

  return (
    <div className="evidence-page">
      <div className="page-head">
        <div>
          <span className="eyebrow">业绩证据</span>
          <h1>近三年同类业绩，材料是否成套</h1>
          <p>按业绩项目归集合同、发票、验收报告和公告，便于核对一个业绩是否形成完整证据链。</p>
        </div>
        <Button onClick={() => void load()} loading={loading}>刷新业绩</Button>
      </div>

      <div className="summary-strip">
        <SummaryPill value={summary.instances} label="业绩项目" />
        <SummaryPill value={summary.materials} label="引用材料" />
        <SummaryPill
          value={summary.score_points ?? 0}
          label={summary.score_max != null ? `原文预估（满分 ${summary.score_max}）` : "原文预估分"}
          tone={summary.score_points != null && summary.score_max != null && summary.score_points < summary.score_max ? "warning" : "success"}
        />
        <SummaryPill value={missingTotal} label="缺合同项目" tone={missingTotal ? "danger" : undefined} />
      </div>

      <div className="soft-note">
        <span className="soft-note-mark">i</span>
        <p>
          本页只组织“近三年同类业绩”这一类证明材料，不是资格或评分结论。
          原文数量提示 {quantity.min}–{quantity.max} 个项目，{scoreText}；
          这里的预估分只按原文口径计算，最终以评标结果为准。
        </p>
      </div>

      {!data.valid && (
        <Alert
          type="warning"
          showIcon
          message="这份业绩清单的引用关系还需要核对"
          description="有些材料或业绩项目之间没有形成完整对应，请以原件和核验结果为准。"
        />
      )}

      {data.manifest.notes.length > 0 && (
        <details className="manifest-notes">
          <summary>评分口径与材料归并说明</summary>
          <p>
            {data.manifest.notes
              .map((note) => cleanText(note).replace(/\bc02\b\s*/gi, "本项"))
              .join("；")}
          </p>
        </details>
      )}

      {data.issues.length > 0 && (
        <section className="issue-section">
          <h2>需要核对的地方</h2>
          {data.issues.map((issue, index) => (
            <div className={`issue-row ${issue.severity === "error" ? "is-error" : ""}`} key={index}>
              <Tag bordered={false} className={`mini-tag ${issue.severity === "error" ? "is-danger" : "is-warning"}`}>
                {issue.severity === "error" ? "需要修正" : "提示"}
              </Tag>
              <p>{cleanText(issue.message)}</p>
            </div>
          ))}
        </section>
      )}

      <section className="instance-section">
        <div className="section-head">
          <div>
            <h2>按业绩项目查看</h2>
            <p>一个业绩项目是一段可以作为同类业绩的合同项目，下面的材料共同说明它。</p>
          </div>
          <span className="count-pill">{data.instances.length} 个业绩项目</span>
        </div>

        <div className="instance-list">
          {data.instances.map((instance: ResolvedManifestInstance) => {
            const missing = instance.missing_required_roles || [];
            return (
              <article className="instance-card" key={instance.instance_key}>
                <div className="instance-head">
                  <div>
                    <h3>{cleanText(instance.title) || "未命名业绩项目"}</h3>
                    <div className="mini-tags">
                      <Tag bordered={false} className="mini-tag">
                        {instance.score_state === "full"
                          ? "材料较完整"
                          : instance.score_state === "partial"
                            ? "只有部分材料"
                            : "尚未形成计分材料"}
                      </Tag>
                      {instance.score_points != null && (
                        <Tag bordered={false} className="mini-tag is-success">
                          按原文预估 {instance.score_points} 分
                        </Tag>
                      )}
                      {missing.length > 0 && (
                        <Tag bordered={false} className="mini-tag is-danger">
                          缺 {missing.map(roleLabel).join("、")}
                        </Tag>
                      )}
                    </div>
                  </div>
                </div>

                {missing.length > 0 && (
                  <div className="instance-warning">
                    这个业绩项目缺少合同材料，暂时无法证明该项目业绩。需要人工核对，不等于资格失败。
                  </div>
                )}
                {instance.score_state === "partial" && (
                  <p className="instance-note">
                    合同已经可以证明这项业绩；缺少验收材料只影响加分，不代表业绩不存在。
                  </p>
                )}
                {instance.score_note && instance.score_state !== "partial" && (
                  <p className="instance-note">{cleanText(instance.score_note)}</p>
                )}

                <div className="evidence-rows">
                  {instance.materials.map((material: ResolvedManifestMaterial, index: number) => (
                    <div className="evidence-row" key={`${instance.instance_key}-${material.role}-${index}`}>
                      <div className="evidence-role">
                        <strong>{roleLabel(material.role)}</strong>
                        <span>{material.required ? "必需" : "可选"}</span>
                      </div>
                      <div className="evidence-main">
                        <p>
                          {material.titles.length
                            ? cleanText(material.titles[0])
                            : material.material_types.map(label).join("、") || "材料名称待核对"}

                        </p>
                        <span>
                          {Array.from(new Set(material.material_types.map(label))).join("、") ||
                            "类型待核对"}{" "}
                          · {material.file_ids.length} 个文件 · {material.fact_count} 项信息
                        </span>
                      </div>
                      <Status value={material.extraction_state} meta={materialStatus(material.extraction_state)} />
                    </div>
                  ))}
                  {!instance.materials.length && (
                    <p className="mapping-empty">这个业绩项目还没有关联到材料。</p>
                  )}
                </div>
              </article>
            );
          })}
          {!data.instances.length && (
            <div className="empty-panel compact">
              <h3>还没有形成业绩项目</h3>
              <p>上传并识别合同、发票或验收材料后，系统会尝试按项目归集。</p>
            </div>
          )}
        </div>
      </section>

      <p className="page-footnote">
        另有 {data.unreferenced_current_material_ids.length} 份当前材料没有直接用于这项业绩说明。
        它们可能对应其他资格、人员或信用要求，不是材料缺失。
      </p>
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
