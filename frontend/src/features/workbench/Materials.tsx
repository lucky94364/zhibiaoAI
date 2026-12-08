import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Collapse,
  Drawer,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import { ApiError, get, intentKey, write } from "../../api/client";
import type { Bag, FileRecord, Material } from "../../api/types";
import Source from "./Source";
import FileTree from "./FileTree";
import { mutation, References, useWorkspace } from "./shared";
import {
  cleanText,
  factValue,
  fieldLabel,
  fileStatus,
  friendlyError,
  label,
  materialFacts,
  materialStatus,
  materialSubject,
  materialSummary,
  materialType,
  readable,
  Status,
  userNotes,
} from "./presentation";

const TYPES = [
  "business_license",
  "qualification_certificate",
  "personnel_certificate",
  "financial_report",
  "performance_contract",
  "product_document",
  "bank_credit_proof",
  "tax_payment_proof",
  "social_security_proof",
  "credit_query",
  "performance_acceptance",
  "invoice",
  "commitment",
  "commercial_response",
  "performance_package",
  "award_notice",
  "id_card",
  "unknown",
];
const typeOptions = TYPES.map((value) => ({ value, label: label(value) }));

const fileCollator = new Intl.Collator("zh-Hans-CN", { numeric: true, sensitivity: "base" });

/** Display path and stable natural order: folders/names before random file IDs. */
function filePath(file: FileRecord) {
  return file.relative_path || file.original_name;
}
function compareFiles(left: FileRecord, right: FileRecord) {
  return (
    fileCollator.compare(filePath(left), filePath(right)) ||
    fileCollator.compare(left.original_name, right.original_name) ||
    fileCollator.compare(left.file_id, right.file_id)
  );
}
function statusRank(file: FileRecord) {
  const rank = ["processing", "queued", "running", "pending", "partial", "failed", "succeeded"];
  const index = rank.indexOf(file.parse_state);
  return index < 0 ? rank.length : index;
}
function directFolder(file: FileRecord) {
  const path = file.relative_path || "";
  const cut = path.lastIndexOf("/");
  return cut > 0 ? path.slice(0, cut) : "";
}

type ConfirmRow = {
  fact_id: string;
  source_block_id: string;
  field: string;
  value: string;
  text: string;
  normalized: unknown;
  checked: boolean;
};

/** 材料库把后端识别结果翻译成可核对的材料卡片。
 * 所有确认、订正和归组仍调用原接口；页面只隐藏 ID、JSON 和内部状态字段。
 */
export default function Materials() {
  const w = useWorkspace();
  const [tab, setTab] = useState<"materials" | "files">("materials");
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [stateFilter, setStateFilter] = useState("all");
  const [history, setHistory] = useState(false);
  const [visible, setVisible] = useState(12);
  const [mids, setMids] = useState<React.Key[]>([]);
  const [fileIds, setFileIds] = useState<React.Key[]>([]);
  const [fileKind, setFileKind] = useState("all");
  const [viewFile, setViewFile] = useState<FileRecord>();
  const [selected, setSelected] = useState<Material>();
  const [panel, setPanel] = useState<"class" | "correct" | "confirm">();
  const [correctFact, setCorrectFact] = useState<Bag>();
  const [confirmRows, setConfirmRows] = useState<ConfirmRow[]>([]);
  const [acceptQuestions, setAcceptQuestions] = useState(false);
  const [editRevision, setEditRevision] = useState(w.project.input_revision);
  const [error, setError] = useState("");
  const [group, setGroup] = useState(false);
  const [relation, setRelation] = useState("same_document");
  const [memberRoles, setMemberRoles] = useState<Record<string, string>>({});
  const [uploadOpen, setUploadOpen] = useState(false);
  const [kind, setKind] = useState<"material" | "tender">("material");
  const [pending, setPending] = useState<File[]>([]);
  const [layoutFile, setLayoutFile] = useState<File>();
  const [uploadIssue, setUploadIssue] = useState("");
  const [packageMode, setPackageMode] = useState(false);
  const [packageTitle, setPackageTitle] = useState("");
  const [folderGrouping, setFolderGrouping] = useState(true);
  const [profile, setProfile] = useState<Bag>();
  const [profileLoading, setProfileLoading] = useState(false);
  const [ignoredSuggestions, setIgnoredSuggestions] = useState<string[]>([]);
  const [classForm] = Form.useForm();
  const [correctForm] = Form.useForm();
  const [confirmForm] = Form.useForm();
  const [groupForm] = Form.useForm();

  useEffect(() => setVisible(12), [query, typeFilter, stateFilter, history]);
  useEffect(() => {
    setPanel(undefined);
    setCorrectFact(undefined);
    setConfirmRows([]);
    setError("");
  }, [selected]);

  const current = w.materials.filter((m) => m.artifact_state === "current");
  const usable = current.filter((m) => m.extraction_state === "usable").length;
  const needsCheck = current.filter((m) => m.extraction_state !== "usable").length;
  const types = Array.from(new Set(current.map((m) => m.material_type))).filter(Boolean);
  const catalog = w.materials
    .filter((m) => (history ? true : m.artifact_state === "current"))
    .filter((m) => typeFilter === "all" || m.material_type === typeFilter)
    .filter((m) => {
      if (stateFilter === "all") return true;
      if (stateFilter === "usable") return m.extraction_state === "usable";
      if (stateFilter === "needs_review") return m.extraction_state === "needs_review";
      if (stateFilter === "partial") return m.extraction_state === "partial";
      return m.extraction_state === stateFilter;
    })
    .filter((m) => {
      if (!query.trim()) return true;
      const text = [m.title, m.entity_name, m.person_name, m.material_type, ...(m.facts || []).map(factValue)]
        .join(" ")
        .toLowerCase();
      return text.includes(query.trim().toLowerCase());
    });
  const visibleMaterials = catalog.slice(0, visible);
  const latestExtraction = [...w.activity.jobs]
    .reverse()
    .find(
      (j) =>
        j.kind === "extract_materials" &&
        j.state === "succeeded" &&
        Array.isArray(j.output?.group_suggestions),
    );
  // 活动索引已按新到旧返回；只对最近一次材料识别显示失败文件夹提示。
  const latestMaterialJob = w.activity.jobs.find(
    (j) => j.kind === "extract_materials",
  );
  const failedFolders = latestMaterialJob?.failed_folders || [];
  const suggestions = (latestExtraction?.output?.group_suggestions || []).filter(
    (s: Bag) =>
      !ignoredSuggestions.includes(String(s.reason)) && (s.member_material_ids || []).length >= 2,
  );
  const materialMap = new Map(w.materials.map((m) => [m.material_id, m]));
  const fileMap = new Map(w.files.map((f) => [f.file_id, f]));

  async function retryFailedFolder(folderIndex: number) {
    if (!latestMaterialJob) return;
    await w.mutate(
      mutation(
        `/projects/${w.project.project_id}/material-extractions/${latestMaterialJob.job_id}/folders/${folderIndex}/retry`,
        { expected_input_revision: w.project.input_revision },
      ),
    );
  }

  const selectedFiles = w.files.filter((f) => fileIds.includes(f.file_id));
  const selectedKinds = new Set(selectedFiles.map((f) => f.source_kind));
  const extractKind = selectedKinds.size === 1 ? [...selectedKinds][0] : undefined;
  const extracting = w.activity.jobs.some(
    (j) =>
      ["extract_requirements", "extract_materials"].includes(j.kind) &&
      ["queued", "running"].includes(j.state),
  );
  const filteredFiles = [...w.files]
    .filter((f) => fileKind === "all" || f.source_kind === fileKind)
    .sort(compareFiles);
  const selectedFolders = new Map<string, number>();
  for (const file of selectedFiles) {
    const folder = directFolder(file);
    if (folder) selectedFolders.set(folder, (selectedFolders.get(folder) || 0) + 1);
  }
  const looseSelected = selectedFiles.filter((file) => !directFolder(file)).length;
  const folderPreview = [...selectedFolders.keys()].slice(0, 2).join("、");

  function beginPanel(next: "class" | "correct" | "confirm") {
    if (!selected) return;
    setError("");
    setEditRevision(w.project.input_revision);
    if (next === "class") {
      classForm.setFieldsValue({
        material_type: selected.material_type,
        labels: selected.labels,
        reason: "",
      });
    }
    if (next === "correct") {
      const facts = (selected.facts || []).filter((f) => f.source_refs?.length);
      const first = facts[0];
      setCorrectFact(first);
      correctForm.resetFields();
      if (first) fillCorrection(first, correctForm);
    }
    if (next === "confirm") {
      const rows = (selected.facts || [])
        .filter((f) => f.source_refs?.length)
        .map((f) => {
          const ref = f.source_refs[0];
          return {
            fact_id: f.fact_id,
            source_block_id: ref.block_id,
            field: fieldLabel(f.field_key),
            value: factValue(f),
            text: String(f.raw_value ?? ref.quote ?? factValue(f)),
            normalized: f.normalized_value ?? f.raw_value,
            checked: true,
          };
        });
      setConfirmRows(rows);
      setAcceptQuestions(false);
      confirmForm.resetFields();
    }
    setPanel(next);
  }

  function fillCorrection(fact: Bag, form: typeof correctForm) {
    form.setFieldsValue({
      fact_id: fact.fact_id,
      transcription_text: String(fact.raw_value ?? fact.source_refs?.[0]?.quote ?? factValue(fact)),
      value: factValue(fact),
      unit: fact.unit || "",
      reason: "",
    });
  }

  async function uploadPending() {
    if (!pending.length) return;
    const files = pending;
    const companion = files.length === 1 && /\.docx?$/i.test(files[0].name) ? layoutFile : undefined;
    const requests = files.map((file) => {
      const body = new FormData();
      body.set("file", file);
      body.set("source_kind", kind);
      body.set("relative_path", uploadRelativePath(file));
      if (companion) body.set("layout_file", companion);
      return { key: intentKey(), body, file };
    });
    const result = await w.mutate(async () => {
      for (const request of requests) {
        try {
          await write(`/projects/${w.project.project_id}/files`, request.body, request.key);
        } catch (error) {
          if (error instanceof ApiError && error.code === "FILE_PATH_INVALID") {
            const shown = request.file.webkitRelativePath || request.file.name;
            throw new ApiError(
              422,
              "FILE_PATH_INVALID",
              `文件“${shown}”的目录或文件名不能保存，请检查是否含反斜杠、.. 或开头的斜杠。`,
              error.details,
              error.requestId,
            );
          }
          throw error;
        }
      }
      return true;
    });
    if (result) {
      setUploadOpen(false);
      setPending([]);
      setLayoutFile(undefined);
      setUploadIssue("");
      setTab("files");
    }
  }

  async function parseFile(file: FileRecord) {
    await w.mutate(mutation(`/files/${file.file_id}/parse`, {}));
  }

  // 材料页的“一键识别”只提交尚未完成/失败的当前材料文件；已识别、
  // 正在识别、已替换/停用以及补材暂存文件都跳过，避免覆盖较新的解析任务。
  const materialFiles = w.files.filter((f) => f.source_kind === "material");
  const activeMaterialFiles = materialFiles.filter(
    (f) => !f.supplement_operation_id && !["superseded", "disabled"].includes(f.active_state),
  );
  const parseTargets = activeMaterialFiles.filter(
    (f) => !["succeeded", "processing", "queued", "running"].includes(f.parse_state),
  );
  const processingMaterials = activeMaterialFiles.filter((f) =>
    ["processing", "queued", "running"].includes(f.parse_state),
  ).length;

  async function parseAllMaterials() {
    if (!parseTargets.length) return;
    // 同一批使用稳定键：网络中断后“重试这次操作”重放原键，
    // 不会为已经受理的文件再创建一次解析任务。
    const batchKey = intentKey();
    const requests = parseTargets.map((file) => ({
      file,
      key: `${batchKey}:${file.file_id}`,
    }));
    await w.mutate(async () => {
      try {
        for (const request of requests) {
          await write(`/files/${request.file.file_id}/parse`, {}, request.key);
        }
      } catch (error) {
        // 中途失败也要刷新，让用户看到前面已经受理的文件；
        // 原错误继续交给统一错误提示，不伪造整批成功。
        await w.refresh();
        throw error;
      }
      return requests.length;
    });
  }

  async function extractSelected() {
    if (!selectedFiles.length || !extractKind) return;
    const body: Bag = {
      file_ids: selectedFiles.map((f) => f.file_id),
      expected_input_revision: w.project.input_revision,
    };
    if (extractKind === "tender") body.strategy = "semantic_v2";
    if (extractKind === "material") {
      if (packageMode) {
        body.package = {
          title: packageTitle.trim() || `材料包（${selectedFiles.length} 份）`,
          relation_hint: "evidence_set",
        };
      } else {
        body.group_by_folder = folderGrouping;
      }
    }
    const result = await w.mutate(
      mutation(
        `/projects/${w.project.project_id}/${extractKind === "tender" ? "requirement" : "material"}-extractions`,
        body,
      ),
    );
    if (result) {
      setFileIds([]);
      setPackageMode(false);
      setPackageTitle("");
    }
  }

  async function loadProfile() {
    setProfileLoading(true);
    setError("");
    try {
      setProfile(await get<Bag>(`/projects/${w.project.project_id}/material-profile`));
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setProfileLoading(false);
    }
  }

  function openGroup(ids: React.Key[], title = "", nextRelation = "same_document") {
    if (ids.length < 2) return;
    setMids(ids);
    setGroup(true);
    setEditRevision(w.project.input_revision);
    setMemberRoles({});
    setRelation(nextRelation);
    groupForm.resetFields();
    groupForm.setFieldsValue({
      title,
      material_type: "performance_package",
      relation_kind: nextRelation,
    });
  }

  const materialPanel = (
    <>
      <div className="summary-strip">
        <SummaryPill value={current.length} label="当前材料" />
        <SummaryPill value={usable} label="识别完整" tone={usable ? "success" : undefined} />
        <SummaryPill value={needsCheck} label="待核对" tone={needsCheck ? "warning" : undefined} />
        <SummaryPill value={types.length} label="材料类型" />
      </div>

      <div className="soft-note">
        <span className="soft-note-mark">i</span>
        <p>
          材料卡片展示系统从原件中读到的信息。标签和归类只用于整理，不代表证明材料已经可用；
          识别不清、空白或未加载都会保留为待核对，不会自动算作材料齐全。
        </p>
      </div>

      {latestMaterialJob && failedFolders.length > 0 && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message={`上次材料识别有 ${failedFolders.length} 个文件夹未完成`}
          description={
            <div>
              <p>系统会继续处理其余文件夹；失败文件夹可以单独重试，不会重跑已成功的部分。</p>
              <Space wrap>
                {failedFolders.map((folder, index) => (
                  <Button
                    key={`${folder.folder || folder.label || "root"}-${index}`}
                    size="small"
                    loading={w.busy}
                    disabled={extracting}
                    onClick={() => void retryFailedFolder(index)}
                  >
                    重试 {folder.label || folder.folder || "根目录文件"}
                  </Button>
                ))}
              </Space>
            </div>
          }
        />
      )}

      <div className="filter-bar">
        <Input.Search
          allowClear
          placeholder="搜索材料名称、主体或识别内容"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="search-input"
        />
        <Select
          value={typeFilter}
          onChange={setTypeFilter}
          options={[{ value: "all", label: "全部类型" }, ...types.map((t) => ({ value: t, label: label(t) }))]}
        />
        <Select
          value={stateFilter}
          onChange={setStateFilter}
          options={[
            { value: "all", label: "全部状态" },
            { value: "usable", label: "识别完整" },
            { value: "needs_review", label: "待核对" },
            { value: "partial", label: "部分识别" },
            { value: "failed", label: "识别失败" },
          ]}
        />
        <Checkbox checked={history} onChange={(e) => setHistory(e.target.checked)}>
          包含历史版本
        </Checkbox>
        <span className="filter-count">共 {catalog.length} 项</span>
      </div>

      <div className="group-bar">
        <div>
          <b>整理材料</b>
          <span>把同一份文件的多页，或同一事项的合同、发票、验收材料合成一组。</span>
        </div>
        <Select
          mode="multiple"
          allowClear
          maxTagCount="responsive"
          placeholder="选择要归组的材料"
          value={mids}
          onChange={setMids}
          options={current.map((m) => ({ value: m.material_id, label: cleanText(m.title) }))}
          className="group-select"
        />
        <Button disabled={mids.length < 2 || w.busy} onClick={() => openGroup(mids)}>
          归组所选（{mids.length}）
        </Button>
      </div>

      {suggestions.length > 0 && (
        <details className="suggestion-block">
          <summary>
            系统发现 {suggestions.length} 组可能相关的材料
            <span className="muted">需要人工核对</span>
          </summary>
          <p className="muted">
            这些只是根据页面和材料内容给出的整理建议，不会自动建立关系，也不代表材料真实或齐全。
          </p>
          {suggestions.map((s: Bag, index: number) => (
            <div className="suggestion-item" key={`${s.reason}-${index}`}>
              <div>
                <strong>{suggestionTitle(s.relation_kind)}</strong>
                <p>{cleanText(s.reason)}</p>
                <span className="muted">
                  {(s.member_material_ids || [])
                    .map((id: string) => materialMap.get(id)?.title)
                    .filter(Boolean)
                    .join("、")}
                </span>
              </div>
              <Space>
                <Button
                  size="small"
                  type="primary"
                  disabled={w.busy}
                  onClick={() => {
                    const ids = (s.member_material_ids || []).filter((id: string) => {
                      const m = materialMap.get(id);
                      return m && m.artifact_state === "current";
                    });
                    if (ids.length < 2) return;
                    openGroup(
                      ids,
                      suggestionTitle(s.relation_kind),
                      s.relation_kind === "duplicate_views" ? "duplicate_views" : "same_document",
                    );
                  }}
                >
                  核对并归组
                </Button>
                <Button
                  size="small"
                  onClick={() =>
                    setIgnoredSuggestions((old) => [...old, String(s.reason)])
                  }
                >
                  忽略
                </Button>
              </Space>
            </div>
          ))}
        </details>
      )}

      {visibleMaterials.length ? (
        <div className="material-grid">
          {visibleMaterials.map((m) => (
            <MaterialCard key={m.material_id} material={m} files={m.file_ids.map((id) => fileMap.get(id)).filter(Boolean) as FileRecord[]} open={() => setSelected(m)} />
          ))}
        </div>
      ) : (
        <div className="empty-panel">
          <div className="empty-illustration" aria-hidden="true">▤</div>
          <h3>{current.length ? "没有符合筛选条件的材料" : "还没有材料"}</h3>
          <p>
            {current.length
              ? "可以清除筛选，或切换到“原件与识别”查看上传的文件。"
              : "先上传营业执照、资质证书、合同等原件，再识别成材料。"}
          </p>
          <Button type="primary" onClick={() => (current.length ? resetFilters() : setUploadOpen(true))}>
            {current.length ? "清除筛选" : "上传原件"}
          </Button>
        </div>
      )}
      {visibleMaterials.length < catalog.length && (
        <div className="load-more">
          <Button onClick={() => setVisible((n) => n + 12)}>显示更多（还有 {catalog.length - visibleMaterials.length} 项）</Button>
        </div>
      )}
    </>
  );

  function resetFilters() {
    setQuery("");
    setTypeFilter("all");
    setStateFilter("all");
    setHistory(false);
  }

  const filePanel = (
    <>
      <div className="step-guide">
        <div className={w.files.length ? "done" : "active"}>
          <span>1</span>
          <div><b>上传原件</b><small>招标文件、证书、合同等</small></div>
        </div>
        <div className={w.files.some((f) => f.parse_state === "succeeded") ? "done" : w.files.length ? "active" : ""}>
          <span>2</span>
          <div><b>识别文件</b><small>读取文字和页面</small></div>
        </div>
        <div className={w.materials.length ? "done" : ""}>
          <span>3</span>
          <div><b>整理成材料</b><small>选择文件后提取</small></div>
        </div>
      </div>

      <div className="file-toolbar">
        <div>
          <Button type="primary" onClick={() => setUploadOpen(true)}>上传原件</Button>
          <Button
            onClick={() => void parseAllMaterials()}
            loading={w.busy}
            disabled={!parseTargets.length || w.busy}
            title="只处理未识别/识别失败的材料；已识别、识别中、已替换/停用和补材暂存文件会跳过"
          >
            {parseTargets.length
              ? `一键识别材料（${parseTargets.length}）`
              : processingMaterials
                ? `材料识别中（${processingMaterials}）`
                : activeMaterialFiles.length
                  ? "材料均已识别"
                  : materialFiles.length
                    ? "没有可识别的材料"
                    : "还没有材料"}
          </Button>
          <span className="muted">支持 PDF、图片和 Word；Word 建议同时提供 PDF。</span>
        </div>
        <div className="file-kind-filter">
          {[
            ["all", `全部 ${w.files.length}`],
            ["material", `材料 ${w.files.filter((f) => f.source_kind === "material").length}`],
            ["tender", `招标文件 ${w.files.filter((f) => f.source_kind === "tender").length}`],
          ].map(([key, text]) => (
            <button key={key} className={fileKind === key ? "active" : ""} onClick={() => setFileKind(key)}>
              {text}
            </button>
          ))}
        </div>
      </div>

      {fileIds.length > 0 && (
        <div className={`extract-bar${!extractKind ? " is-warning" : ""}`}>
          <div>
            <b>已选 {selectedFiles.length} 份文件</b>
            <span>
              {!extractKind
                ? "招标文件和材料文件不能一起提取，请只选择同一用途。"
                : extractKind === "tender"
                  ? "将从中提取招标要求。"
                  : "将识别为材料，并保留原页和来源。"}
            </span>
            {extractKind === "material" && (
              <>
                <div className="package-line">
                  <Checkbox checked={packageMode} onChange={(e) => setPackageMode(e.target.checked)}>
                    这些文件是同一套材料
                  </Checkbox>
                  {packageMode && (
                    <Input
                      value={packageTitle}
                      onChange={(e) => setPackageTitle(e.target.value)}
                      placeholder="给这套材料起个名字，例如：某项目合同、发票与验收"
                      className="package-title"
                    />
                  )}
                </div>
                <div className="package-line folder-line">
                  <Checkbox
                    checked={folderGrouping}
                    disabled={packageMode}
                    onChange={(e) => setFolderGrouping(e.target.checked)}
                  >
                    按文件夹各作为一份材料
                  </Checkbox>
                  <span className="muted">
                    {packageMode
                      ? "已改用手动材料包，文件夹提示不生效。"
                      : !folderGrouping
                        ? "已关闭文件夹合并，将逐份识别；识别出不同材料仍会拆开。"
                        : selectedFolders.size
                          ? `将按 ${selectedFolders.size} 个文件夹${folderPreview ? `（${folderPreview}${selectedFolders.size > 2 ? "等" : ""}）` : ""}合并理解${looseSelected ? `，另有 ${looseSelected} 个根目录文件保持独立` : ""}；识别出不同材料仍会拆开。`
                          : "所选文件没有目录信息，将逐份识别；识别出不同材料仍会拆开。"}
                  </span>
                </div>
              </>
            )}
          </div>
          <Button
            type="primary"
            loading={w.busy}
            disabled={!extractKind || extracting}
            onClick={() => void extractSelected()}
          >
            {extractKind === "tender" ? "提取招标要求" : "识别所选材料"}
          </Button>
        </div>
      )}

      <Table
        rowKey="file_id"
        dataSource={filteredFiles}
        scroll={{ x: 900 }}
        pagination={{ pageSize: 12, showSizeChanger: false }}
        rowSelection={{
          selectedRowKeys: fileIds,
          onChange: setFileIds,
          getCheckboxProps: (f: FileRecord) => ({
            disabled:
              !!f.supplement_operation_id ||
              f.active_state === "superseded" ||
              f.parse_state !== "succeeded",
          }),
        }}
        columns={[
          {
            title: "文件",
            width: 330,
            sorter: compareFiles,
            defaultSortOrder: "ascend",
            render: (_: unknown, f: FileRecord) => (
              <div className="file-name-cell">
                <strong>{cleanText(f.original_name)}</strong>
                {f.relative_path && f.relative_path !== f.original_name && (
                  <span className="muted">{cleanText(f.relative_path)}</span>
                )}
                <div className="mini-tags">
                  <Tag bordered={false} className="mini-tag">
                    {f.source_kind === "tender" ? "招标文件" : "材料"}
                  </Tag>
                  {f.version_no > 1 && <Tag bordered={false} className="mini-tag">第 {f.version_no} 版</Tag>}
                  {f.supplement_operation_id && <Tag bordered={false} className="mini-tag is-muted">补充上传</Tag>}
                </div>
              </div>
            ),
          },
          {
            title: "页数",
            width: 80,
            sorter: (left: FileRecord, right: FileRecord) =>
              (left.page_count ?? -1) - (right.page_count ?? -1),
            render: (_: unknown, f: FileRecord) => (f.page_count != null ? `${f.page_count} 页` : "—"),
          },
          {
            title: "处理状态",
            width: 150,
            sorter: (left: FileRecord, right: FileRecord) =>
              statusRank(left) - statusRank(right) ||
              fileCollator.compare(filePath(left), filePath(right)),
            render: (_: unknown, f: FileRecord) => (
              <div className="status-stack">
                <Status value={f.parse_state} meta={fileStatus(f)} />
                {f.parse_state === "failed" && <span className="tiny-warning">可以重新识别</span>}
              </div>
            ),
          },
          {
            title: "操作",
            width: 220,
            render: (_: unknown, f: FileRecord) => (
              <Space wrap size={4}>
                <Button size="small" onClick={() => setViewFile(f)}>查看原文</Button>
                <Button
                  size="small"
                  disabled={w.busy || !!f.supplement_operation_id || f.active_state === "superseded" || f.parse_state === "processing"}
                  onClick={() => void parseFile(f)}
                >
                  {f.parse_state === "succeeded" ? "重新识别" : "识别文件"}
                </Button>
              </Space>
            ),
          },
        ]}
        locale={{ emptyText: "还没有文件。先上传原件，再识别文件。" }}
      />

      <div className="profile-block">
        <div>
          <b>原件检查</b>
          <span>检查缺页、重复页和疑似水印，不会修改或删除文件。</span>
        </div>
        <Button size="small" loading={profileLoading} onClick={() => void loadProfile()}>
          检查页面完整性
        </Button>
      </div>
      {error && <p className="form-error">{error}</p>}
      {profile && <ProfileSummary profile={profile} files={w.files} />}

      {w.files.length > 0 && (
        <details className="tree-block">
          <summary>按原目录查看</summary>
          <FileTree files={w.files} open={setViewFile} />
        </details>
      )}
    </>
  );

  return (
    <div className="materials-page">
      <div className="page-head">
        <div>
          <span className="eyebrow">材料库</span>
          <h1>把原件整理成可核验的材料</h1>
          <p>保留原目录和页码；识别、分类和归组只帮助整理，不代替对原件和签章的核对。</p>
        </div>
        <Button type="primary" size="large" onClick={() => setUploadOpen(true)}>
          上传原件
        </Button>
      </div>

      <div className="view-switch">
        <button className={tab === "materials" ? "active" : ""} onClick={() => setTab("materials")}>
          材料 <span>{current.length}</span>
        </button>
        <button className={tab === "files" ? "active" : ""} onClick={() => setTab("files")}>
          原件与识别 <span>{w.files.length}</span>
        </button>
      </div>

      {tab === "materials" ? materialPanel : filePanel}

      {viewFile && (
        <Source pid={w.project.project_id} file={viewFile} close={() => setViewFile(undefined)} />
      )}

      <Drawer
        width={740}
        open={!!selected}
        onClose={() => setSelected(undefined)}
        title={selected ? cleanText(selected.title) : "材料详情"}
        className="detail-drawer"
      >
        {selected && (
          <div className="detail-content">
            <div className="mini-tags">
              <Tag bordered={false} className="mini-tag">{label(selected.material_type)}</Tag>
              <Status value={selected.extraction_state} meta={materialStatus(selected.extraction_state)} />
              {selected.artifact_state !== "current" && (
                <Tag bordered={false} className="mini-tag is-muted">历史版本</Tag>
              )}
              {selected.provenance?.call?.is_simulated && (
                <Tag bordered={false} className="mini-tag is-warning">模拟识别</Tag>
              )}
            </div>
            <p className="detail-lead">{materialSummary(selected)}</p>
            <p className="muted">主体：{materialSubject(selected)}</p>
            {selected.provenance?.package && (
              <p className="muted">
                整理边界：
                {selected.provenance.package_origin === "folder"
                  ? `上传文件夹“${cleanText(selected.provenance.folder || selected.provenance.package.title)}”`
                  : `手动材料包“${cleanText(selected.provenance.package.title)}”`}
                。文件夹或包名只用于默认合并理解，不替代原件和页码；识别出不同材料时会拆成多张卡。
              </p>
            )}

            <Space wrap className="detail-actions">
              <Button disabled={w.busy || selected.artifact_state !== "current"} onClick={() => beginPanel("class")}>
                订正分类
              </Button>
              <Button
                disabled={w.busy || selected.artifact_state !== "current" || !selected.facts.some((f) => f.source_refs?.length)}
                onClick={() => beginPanel("correct")}
              >
                修改识别结果
              </Button>
              <Button
                disabled={w.busy || selected.artifact_state !== "current" || !selected.facts.some((f) => f.source_refs?.length)}
                onClick={() => beginPanel("confirm")}
              >
                逐项核对
              </Button>
            </Space>

            <section className="detail-section">
              <h3>识别到的信息</h3>
              <div className="fact-list">
                {materialFacts(selected, 6).map((fact, i) => (
                  <div className="fact-row" key={`${fact.key}-${i}`}>
                    <span>{fact.label}</span>
                    <strong>{fact.value}</strong>
                    {fact.ref && <References refs={[fact.ref]} open={w.source} compact />}
                  </div>
                ))}
              </div>
              {selected.facts.length > 6 && (
                <details className="more-facts">
                  <summary>查看全部 {selected.facts.length} 项信息</summary>
                  {selected.facts.map((f, i) => (
                    <div className="fact-row" key={`${f.fact_id}-${i}`}>
                      <span>{fieldLabel(f.field_key)}</span>
                      <strong>{factValue(f)}</strong>
                      <Status value={f.extraction_state} meta={materialStatus(f.extraction_state)} />
                      <References refs={f.source_refs || []} open={w.source} compact />
                    </div>
                  ))}
                </details>
              )}
              {!selected.facts.length && <p className="muted">没有识别到结构化信息，请直接查看原件。</p>}
            </section>

            {userNotes(selected.questions).length > 0 && (
              <section className="detail-section">
                <h3>需要核对的地方</h3>
                <ul className="plain-list warning-list">
                  {userNotes(selected.questions).map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ul>
              </section>
            )}

            <section className="detail-section">
              <h3>来源文件</h3>
              <div className="source-file-list">
                {selected.file_ids.map((id) => {
                  const file = fileMap.get(id);
                  return file ? (
                    <Button key={id} size="small" onClick={() => setViewFile(file)}>
                      {cleanText(file.original_name)}
                    </Button>
                  ) : null;
                })}
              </div>
            </section>

            {selected.group_members?.length > 0 && (
              <section className="detail-section">
                <h3>材料关系</h3>
                <p>{label(selected.relation_kind)}</p>
                <ul className="plain-list">
                  {selected.group_members.map((member: Bag, i: number) => {
                    const m = memberMap(member, materialMap);
                    return (
                      <li key={i}>
                        {m?.title || cleanText(member.title) || "材料"}
                        {member.member_role ? ` · ${label(member.member_role)}` : ""}
                        {m?.material_id === selected.canonical_member_id ? " · 主材料" : ""}
                      </li>
                    );
                  })}
                </ul>
              </section>
            )}

            {panel === "class" && (
              <section className="inline-panel">
                <h3>订正分类</h3>
                <Form form={classForm} layout="vertical" onFinish={async (values) => {
                  const result = await w.mutate(
                    mutation(`/materials/${selected.material_id}/classification`, {
                      expected_input_revision: editRevision,
                      material_type: values.material_type,
                      labels: values.labels,
                      reason: values.reason,
                    }),
                  );
                  if (result) {
                    setSelected(result as Material);
                    setPanel(undefined);
                  }
                }}>
                  <Form.Item label="主类别" name="material_type" rules={[{ required: true }]}>
                    <Select showSearch optionFilterProp="label" options={typeOptions} />
                  </Form.Item>
                  <Form.Item label="标签" name="labels" rules={[{ required: true }]}>
                    <Select mode="multiple" options={typeOptions} />
                  </Form.Item>
                  <Form.Item label="修改理由" name="reason" rules={[{ required: true }]}>
                    <Input.TextArea placeholder="例如：系统把合同归成了产品资料，实际是业绩合同。" />
                  </Form.Item>
                  <PanelActions w={w} close={() => setPanel(undefined)} />
                </Form>
              </section>
            )}

            {panel === "correct" && (
              <section className="inline-panel">
                <h3>修改识别结果</h3>
                {(() => {
                  const facts = (selected.facts || []).filter((f) => f.source_refs?.length);
                  const complex = correctFact && typeof correctFact.normalized_value === "object" && correctFact.normalized_value !== null;
                  return (
                    <>
                      <Form.Item label="选择需要校正的信息">
                        <Select
                          value={correctFact?.fact_id}
                          placeholder="选择一项"
                          options={facts.map((f) => ({
                            value: f.fact_id,
                            label: `${fieldLabel(f.field_key)}：${factValue(f)}`,
                          }))}
                          onChange={(value) => {
                            const fact = facts.find((f) => f.fact_id === value);
                            setCorrectFact(fact);
                            correctForm.resetFields();
                            if (fact) fillCorrection(fact, correctForm);
                          }}
                        />
                      </Form.Item>
                      {complex ? (
                        <Alert
                          type="info"
                          showIcon
                          message="这项信息包含多个值，暂不支持在页面直接校正"
                          description="请保留原样并在复核意见中说明，避免误改结构化内容。"
                        />
                      ) : (
                        <Form form={correctForm} layout="vertical" onFinish={async (values) => {
                          if (!correctFact) return;
                          const normalized = correctedValue(correctFact, values.value);
                          const result = await w.mutate(
                            mutation(`/materials/${selected.material_id}/corrections`, {
                              expected_input_revision: editRevision,
                              reason: values.reason,
                              corrections: [{
                                fact_id: correctFact.fact_id,
                                source_block_id: correctFact.source_refs[0].block_id,
                                transcription_text: values.transcription_text,
                                normalized_value: normalized,
                                unit: values.unit || null,
                              }],
                            }),
                          );
                          if (result) {
                            setSelected(result as Material);
                            setPanel(undefined);
                          }
                        }}>
                          <div className="current-value">
                            <span>当前识别</span>
                            <strong>{correctFact ? factValue(correctFact) : "—"}</strong>
                          </div>
                          <Form.Item
                            label="原件上的原文"
                            name="transcription_text"
                            rules={[{ required: true }]}
                            extra="按原件逐字录入，不要补造看不到的内容。"
                          >
                            <Input.TextArea rows={2} placeholder="按原件逐字录入" />
                          </Form.Item>
                          <Form.Item
                            label="核验用的标准值"
                            name="value"
                            rules={[{ required: true }]}
                            extra="核验时使用的写法；没有特别格式时与原文一致即可。"
                          >
                            <Input placeholder="例如：企业全称、证书编号或日期" />
                          </Form.Item>
                          <Form.Item label="单位（没有就留空）" name="unit">
                            <Input placeholder="例如：万元、天" />
                          </Form.Item>
                          <Form.Item label="修改理由" name="reason" rules={[{ required: true }]}>
                            <Input.TextArea placeholder="说明原件上实际写的是什么，以及为什么要改。" />
                          </Form.Item>
                          <PanelActions w={w} close={() => setPanel(undefined)} />
                        </Form>
                      )}
                    </>
                  );
                })()}
              </section>
            )}

            {panel === "confirm" && (
              <section className="inline-panel">
                <h3>逐项核对</h3>
                <Alert
                  type="info"
                  showIcon
                  message="只确认你亲眼看到的原文"
                  description="确认会记录人工来源；它不认证签章、网站或材料真实性。签章、网页状态和材料完整性仍需另行核对。"
                />
                {confirmRows.map((row, index) => {
                  const fact = selected.facts.find((f) => f.fact_id === row.fact_id);
                  return (
                    <div className="confirm-row" key={row.fact_id}>
                      <Checkbox
                        checked={row.checked}
                        onChange={(e) =>
                          setConfirmRows((old) =>
                            old.map((item, i) => (i === index ? { ...item, checked: e.target.checked } : item)),
                          )
                        }
                      >
                        <strong>{row.field}</strong>
                      </Checkbox>
                      <div className="confirm-value">{row.value}</div>
                      <Input
                        addonBefore="你看到的原文"
                        value={row.text}
                        onChange={(e) =>
                          setConfirmRows((old) =>
                            old.map((item, i) => (i === index ? { ...item, text: e.target.value } : item)),
                          )
                        }
                      />
                      {(fact?.source_refs?.length || 0) > 0 && <References refs={fact?.source_refs || []} open={w.source} compact />}
                    </div>
                  );
                })}
                {selected.facts.length > confirmRows.length && (
                  <p className="muted">
                    有 {selected.facts.length - confirmRows.length} 项信息没有可定位的原文，不能在这里确认。
                  </p>
                )}
                <Form form={confirmForm} layout="vertical" onFinish={async (values) => {
                  const selectedRows = confirmRows.filter((r) => r.checked);
                  if (!selectedRows.length) {
                    setError("至少选择一项已经核对的信息。");
                    return;
                  }
                  const result = await w.mutate(
                    mutation(`/materials/${selected.material_id}/confirmations`, {
                      expected_input_revision: editRevision,
                      reason: values.reason,
                      accept_questions: acceptQuestions,
                      confirmations: selectedRows.map((row) => ({
                        fact_id: row.fact_id,
                        source_block_id: row.source_block_id,
                        transcription_text: row.text,
                        normalized_value: row.normalized,
                      })),
                    }),
                  );
                  if (result) {
                    setSelected(result as Material);
                    setPanel(undefined);
                    setConfirmRows([]);
                  }
                }}>
                  <Form.Item label="核对说明" name="reason" rules={[{ required: true }]}>
                    <Input.TextArea placeholder="例如：已对照原件逐项核对，证书在有效期内。" />
                  </Form.Item>
                  <Checkbox checked={acceptQuestions} onChange={(e) => setAcceptQuestions(e.target.checked)}>
                    我已逐项核对，并确认当前记录的疑问已经处理
                  </Checkbox>
                  {error && <p className="form-error">{error}</p>}
                  <PanelActions w={w} close={() => setPanel(undefined)} />
                </Form>
              </section>
            )}

            <div className="drawer-actions">
              <Button onClick={() => setSelected(undefined)}>关闭</Button>
            </div>
          </div>
        )}
      </Drawer>

      <Modal
        title="归组材料"
        open={group}
        onCancel={() => setGroup(false)}
        footer={null}
        width={620}
        destroyOnHidden
      >
        <p className="review-help">
          归组只表达这些材料属于同一份文件或同一事项，不会把材料自动变成可用，也不会认证真实性。
        </p>
        <div className="group-members">
          {mids.map((id) => {
            const m = materialMap.get(String(id));
            return (
              <div className="group-member" key={id}>
                <span>{cleanText(m?.title) || "材料"}</span>
                <Select
                  allowClear
                  placeholder="这份材料在组里的作用（可选）"
                  value={memberRoles[String(id)]}
                  onChange={(value) =>
                    setMemberRoles((old) => {
                      const next = { ...old };
                      if (value) next[String(id)] = value;
                      else delete next[String(id)];
                      return next;
                    })
                  }
                  options={[
                    ["contract", "合同"],
                    ["acceptance", "验收材料"],
                    ["invoice", "发票"],
                    ["announcement", "公告"],
                    ["certificate", "证书"],
                    ["query", "查询结果"],
                    ["supporting", "辅助材料"],
                    ["other", "其他"],
                  ].map(([value, text]) => ({ value, label: text }))}
                />
              </div>
            );
          })}
        </div>
        <Form form={groupForm} layout="vertical" onFinish={async (values) => {
          const result = await w.mutate(
            mutation(`/projects/${w.project.project_id}/material-groups`, {
              ...values,
              member_material_ids: mids,
              member_roles: memberRoles,
              expected_input_revision: editRevision,
            }),
          );
          if (result) {
            setGroup(false);
            setMids([]);
          }
        }}>
          <Form.Item label="这组材料的名称" name="title" rules={[{ required: true }]}>
            <Input placeholder="例如：某项目合同、发票与验收材料" />
          </Form.Item>
          <div className="two-cols">
            <Form.Item label="组类别" name="material_type" rules={[{ required: true }]}>
              <Select showSearch optionFilterProp="label" options={typeOptions} />
            </Form.Item>
            <Form.Item label="这些材料是什么关系" name="relation_kind" rules={[{ required: true }]}>
              <Select
                onChange={(value) => {
                  setRelation(value);
                  if (value !== "duplicate_views") groupForm.setFieldValue("canonical_member_id", undefined);
                }}
                options={[
                  { value: "same_document", label: "同一份文件的多页或多个视图" },
                  { value: "evidence_set", label: "同一事项的一套证明材料" },
                  { value: "duplicate_views", label: "内容重复的多个视图" },
                ]}
              />
            </Form.Item>
          </div>
          {relation === "duplicate_views" && (
            <Form.Item label="以哪一份为主材料" name="canonical_member_id" rules={[{ required: true }]}>
              <Select
                options={mids.map((id) => ({
                  value: id,
                  label: cleanText(materialMap.get(String(id))?.title) || "材料",
                }))}
              />
            </Form.Item>
          )}
          <Form.Item label="归组理由" name="reason" rules={[{ required: true }]}>
            <Input.TextArea placeholder="说明你核对过哪些页面或内容，为什么它们是同一份材料或同一事项。" />
          </Form.Item>
          <PanelActions w={w} close={() => setGroup(false)} submitText="确认关系" />
        </Form>
      </Modal>

      <UploadDialog
        open={uploadOpen}
        close={() => setUploadOpen(false)}
        kind={kind}
        setKind={setKind}
        pending={pending}
        setPending={setPending}
        layoutFile={layoutFile}
        setLayoutFile={setLayoutFile}
        issue={uploadIssue}
        setIssue={setUploadIssue}
        upload={() => void uploadPending()}
        busy={w.busy}
      />
    </div>
  );
}

function MaterialCard({
  material,
  files,
  open,
}: {
  material: Material;
  files: FileRecord[];
  open: () => void;
}) {
  const facts = materialFacts(material, 3);
  const questions = userNotes(material.questions);
  return (
    <button type="button" className="material-card" onClick={open}>
      <div className="material-card-head">
        <span className="material-glyph" aria-hidden="true">▤</span>
        <div>
          <h3>{cleanText(material.title)}</h3>
          <span>{materialSubject(material)}</span>
        </div>
      </div>
      <div className="mini-tags">
        <Tag bordered={false} className="mini-tag">{materialType(material.material_type)}</Tag>
        <Status value={material.extraction_state} meta={materialStatus(material.extraction_state)} />
        {material.artifact_state !== "current" && <Tag bordered={false} className="mini-tag is-muted">历史版本</Tag>}
      </div>
      <p className="material-summary">{materialSummary(material)}</p>
      {facts.length > 0 && (
        <div className="material-facts">
          {facts.map((fact, i) => (
            <div key={`${fact.key}-${i}`}>
              <span>{fact.label}</span>
              <strong>{fact.value}</strong>
            </div>
          ))}
        </div>
      )}
      {questions.length > 0 && (
        <p className="material-question">
          <span>?</span>
          {questions[0]}
        </p>
      )}
      <div className="material-card-foot">
        <span>{files.map((f) => cleanText(f.original_name)).slice(0, 2).join("、") || "来源文件待核对"}</span>
        <span>查看 →</span>
      </div>
    </button>
  );
}

function PanelActions({ w, close, submitText = "保存" }: { w: ReturnType<typeof useWorkspace>; close: () => void; submitText?: string }) {
  return (
    <div className="form-actions">
      <Button onClick={close}>取消</Button>
      <Button type="primary" htmlType="submit" loading={w.busy}>{submitText}</Button>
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

function suggestionTitle(relation: unknown) {
  if (relation === "duplicate_views") return "可能是重复的多个视图";
  if (relation === "evidence_set") return "可能是同一事项的一套材料";
  return "可能是同一份材料的多页";
}

function memberMap(member: Bag, map: Map<string, Material>) {
  return map.get(String(member.material_id || member.id || ""));
}

function correctedValue(fact: Bag, text: string): unknown {
  const base = fact.normalized_value;
  if (typeof base === "number") {
    const number = Number(text.replace(/[^\d.-]/g, ""));
    return Number.isFinite(number) ? number : text;
  }
  if (typeof base === "boolean") return text === "是" || text.toLowerCase() === "true";
  return text;
}

function ProfileSummary({ profile, files }: { profile: Bag; files: FileRecord[] }) {
  if (profile.error) {
    return <p className="form-error">页面检查暂时不可用，请稍后再试。</p>;
  }
  const quality = profile.quality_summary;
  const continuity = (profile.continuity || []).filter((c: Bag) => c.question);
  const groups = profile.group_candidates || [];
  const duplicates = profile.duplicate_candidates || [];
  const watermarks = (profile.files || []).reduce((sum: number, f: Bag) => {
    return sum + (f.pages || []).filter((p: Bag) => p.watermark_suspected).length;
  }, 0);
  const fileMap = new Map(files.map((f) => [f.file_id, f]));
  if (!continuity.length && !groups.length && !duplicates.length && !watermarks && !quality?.low_text_pages) {
    return <p className="profile-ok">没有发现明显的缺页、重复页或水印提示。</p>;
  }
  return (
    <div className="profile-summary">
      <div className="profile-stats">
        <span><b>{quality?.pages ?? files.reduce((sum, f) => sum + (f.page_count || 0), 0)}</b> 页</span>
        {watermarks > 0 && <span><b>{watermarks}</b> 页疑似水印</span>}
        {quality?.low_text_pages > 0 && <span><b>{quality.low_text_pages}</b> 页文字很少</span>}
        {duplicates.length > 0 && <span><b>{duplicates.length}</b> 条重复提示</span>}
      </div>
      {continuity.map((c: Bag, i: number) => (
        <div className="profile-warning" key={i}>
          <strong>{cleanText(c.question)}</strong>
          <span>{fileMap.get(c.file_id)?.original_name || "文件"} · 缺页 {c.missing?.join("、") || "待核对"}</span>
        </div>
      ))}
      {groups.map((g: Bag, i: number) => (
        <div className="profile-note" key={`group-${i}`}>
          <strong>可能是同一套材料</strong>
          <p>{cleanText(g.reason)}</p>
          <span className="muted">
            {(g.members || [])
              .map((m: Bag) => `${cleanText(m.original_name)} 第 ${m.page_index} 页`)
              .join(" · ")}
          </span>
        </div>
      ))}
      {duplicates.map((d: Bag, i: number) => (
        <div className="profile-note" key={`dup-${i}`}>
          <strong>可能有重复页</strong>
          <p>{cleanText(d.reason)}</p>
          <span className="muted">
            {fileMap.get(d.left?.file_id)?.original_name || "文件"} 第 {d.left?.page_index} 页 ↔{" "}
            {fileMap.get(d.right?.file_id)?.original_name || "文件"} 第 {d.right?.page_index} 页
          </span>
        </div>
      ))}
      <p className="muted">这些都只是提示，不会修改材料，也不能反过来当作材料缺失。</p>
    </div>
  );
}

/** 浏览器目录选择器应给出相对路径；部分浏览器会带前导斜杠或 "./"，
 * 这里只做路径规范化，不把文件名或目录当作服务器磁盘路径。 */
function uploadRelativePath(file: File) {
  return (file.webkitRelativePath || "")
    .replace(/^\/+/, "")
    .replace(/^\.\/+/, "")
    .replace(/\/{2,}/g, "/");
}

function UploadDialog({
  open,
  close,
  kind,
  setKind,
  pending,
  setPending,
  layoutFile,
  setLayoutFile,
  issue,
  setIssue,
  upload,
  busy,
}: {
  open: boolean;
  close: () => void;
  kind: "material" | "tender";
  setKind: (kind: "material" | "tender") => void;
  pending: File[];
  setPending: (files: File[] | ((old: File[]) => File[])) => void;
  layoutFile?: File;
  setLayoutFile: (file?: File) => void;
  issue: string;
  setIssue: (text: string) => void;
  upload: () => void;
  busy: boolean;
}) {
  function add(list: FileList | null) {
    if (!list) return;
    const incoming = Array.from(list);
    const allowed = incoming.filter((f) => /\.(pdf|png|jpe?g|docx?)$/i.test(f.name));
    if (allowed.length !== incoming.length) setIssue("只支持 PDF、图片和 Word 文件，其他格式没有加入。");
    else setIssue("");
    setPending((old) => {
      const seen = new Set(old.map((f) => `${f.name}-${f.size}-${f.lastModified}`));
      return [...old, ...allowed.filter((f) => !seen.has(`${f.name}-${f.size}-${f.lastModified}`))];
    });
  }
  return (
    <Modal title="上传原件" open={open} onCancel={close} footer={null} width={620} destroyOnHidden>
      <div className="kind-choice">
        {[
          ["material", "材料文件", "营业执照、证书、合同、发票等"],
          ["tender", "招标文件", "招标公告、采购文件；通常也可在首页上传"],
        ].map(([value, title, hint]) => (
          <button
            key={value}
            className={kind === value ? "active" : ""}
            onClick={() => setKind(value as "material" | "tender")}
          >
            <b>{title}</b>
            <span>{hint}</span>
          </button>
        ))}
      </div>

      {kind === "material" && (
        <p className="muted upload-folder-hint">
          同一个文件夹上传的文件，提取时默认按一份材料理解；如果内容显示是不同材料，仍会拆开。
        </p>
      )}

      <label
        className="upload-drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          add(e.dataTransfer.files);
        }}
      >
        <span className="upload-mark">↑</span>
        <b>把文件拖到这里，或点击选择</b>
        <span>支持 PDF、PNG、JPG、Word；可以一次选择多份</span>
        <input
          type="file"
          multiple
          accept=".pdf,.png,.jpg,.jpeg,.doc,.docx"
          onChange={(e) => {
            add(e.target.files);
            e.target.value = "";
          }}
        />
      </label>

      {pending.length > 0 && (
        <ul className="pending-files">
          {pending.map((file, i) => (
            <li key={`${file.name}-${file.size}-${i}`}>
              <span>{file.name}</span>
              <small>{Math.max(1, Math.round(file.size / 1024))} KB</small>
              <button onClick={() => setPending((old) => old.filter((_, index) => index !== i))}>移除</button>
            </li>
          ))}
        </ul>
      )}

      <Collapse
        ghost
        className="advanced-collapse"
        items={[{
          key: "advanced",
          label: "高级选项",
          children: (
            <div className="advanced-fields">
              <label className="file-pick">
                <span>上传整个文件夹</span>
                <input
                  type="file"
                  multiple
                  {...({ webkitdirectory: "" } as Bag)}
                  onChange={(e) => {
                    add(e.target.files);
                    e.target.value = "";
                  }}
                />
              </label>
              <label className="file-pick">
                <span>Word 的配套 PDF（可选）</span>
                <small>只有一个 Word 时生效；转换效果不好时再提供。</small>
                <input
                  type="file"
                  accept=".pdf"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    setLayoutFile(file);
                    e.target.value = "";
                  }}
                />
              </label>
              {layoutFile && (
                <p className="muted">已选择配套 PDF：{layoutFile.name} <button onClick={() => setLayoutFile(undefined)}>移除</button></p>
              )}
            </div>
          ),
        }]}
      />

      {issue && <p className="form-error">{issue}</p>}
      <div className="form-actions">
        <Button onClick={close}>取消</Button>
        <Button type="primary" loading={busy} disabled={!pending.length} onClick={upload}>
          上传 {pending.length || ""} 个文件
        </Button>
      </div>
    </Modal>
  );
}
