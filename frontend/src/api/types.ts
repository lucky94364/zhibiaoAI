/** Backend-owned business states. JSON details remain inspectable, never inferred. */
export type Json =
  | null
  | boolean
  | number
  | string
  | Json[]
  | { [key: string]: Json };
export type Bag = Record<string, any>;
export interface Context {
  bidder_name: string | null;
  project_leader: string | null;
  deadline: string | null;
  timezone: string;
  consortium_members: string[];
}
export interface Scope {
  label: string;
  source_clause_labels: string[];
  section_titles: string[];
  requirement_domains: string[];
  selection_mode: string;
}
export interface Project {
  project_id: string;
  name: string;
  context: Context;
  scope: Scope;
  input_revision: number;
  state: string;
}
export interface FileRecord {
  file_id: string;
  source_kind: "tender" | "material";
  original_name: string;
  relative_path: string;
  version_no: number;
  logical_file_id: string;
  replaces_file_id: string | null;
  active_state: string;
  parse_state: string;
  page_count: number | null;
  error: Bag | null;
  current_parse_job_id: string | null;
  latest_material_job_id: string | null;
  supplement_operation_id: string | null;
  layout_available?: boolean;
  layout_original_name?: string | null;
  layout_sha256?: string | null;
}
export interface Ref {
  block_id: string;
  quote: string;
  file_id?: string;
  parse_job_id?: string;
  page_index?: number | null;
  printed_page_label?: string | null;
  source_method?: string | null;
}
export interface ChecklistSourceRef extends Ref {
  requirement_id?: string | null;
}
export interface ChecklistScoreCandidate {
  value: number;
  text: string;
}
export interface ChecklistScore {
  points: number | null;
  text: string | null;
  candidates: ChecklistScoreCandidate[];
}
export interface ChecklistVerificationResult {
  requirement_id: string;
  check_state: string | null;
  validity: string;
  action_state: string;
  review_state: string;
  check_id: string | null;
}
export interface ChecklistVerification {
  status:
    | "supported"
    | "partial"
    | "missing"
    | "contradicted"
    | "needs_review"
    | "not_verified"
    | "not_applicable";
  requirement_results: ChecklistVerificationResult[];
  counts: Record<string, number>;
  note: string;
}
export interface ChecklistItem {
  item_key: string;
  item_no: string;
  stage: "qualification" | "commercial";
  title: string;
  review_content: string;
  requirement_text: string;
  evidence_required: string[];
  score: ChecklistScore | null;
  source_refs: ChecklistSourceRef[];
  requirement_ids: string[];
  status: "needs_review" | "missing" | "not_applicable";
  questions: string[];
  verification?: ChecklistVerification | null;
}
export interface ChecklistGroup {
  stage: "qualification" | "commercial";
  title: string;
  items: ChecklistItem[];
}
export interface ChecklistExcluded {
  requirement_id: string;
  title: string;
  category: string;
  reason: "technical" | "procedural" | "unprojected" | "out_of_scope";
}
export interface ChecklistProjection {
  project_id: string;
  profile_version: string;
  scope: {
    stages: Array<"qualification" | "commercial">;
    technical_included: false;
    note: string;
  };
  status: "projected" | "no_requirements";
  items: ChecklistItem[];
  groups: ChecklistGroup[];
  excluded: ChecklistExcluded[];
  summary: {
    requirements_total: number;
    included_requirements: number;
    checklist_items: number;
    missing_items: number;
    source_refs: number;
    technical_excluded: number;
    procedural_excluded: number;
    unprojected: number;
    not_applicable_items: number;
    verification_supported?: number;
    verification_partial?: number;
    verification_missing?: number;
    verification_needs_review?: number;
    verification_contradicted?: number;
    verification_not_verified?: number;
  };
}
export interface MaterialBoardItem {
  item_key: string;
  item_no: string;
  catalog_code: string;
  stage: "qualification" | "commercial";
  title: string;
  standard_content: string;
  project_content: string;
  requirement_text: string;
  evidence_required: string[];
  source_refs: ChecklistSourceRef[];
  requirement_ids: string[];
  review_state: "pending" | "confirmed" | "stale";
  status: "matched";
  questions: string[];
  verification: ChecklistVerification | null;
}
export interface AttentionBoardItem {
  item_key: string;
  item_no: string;
  title: string;
  content: string;
  attention_kind: "technical" | "procedural" | "commercial";
  category: string;
  requirement_domain: string;
  source_refs: ChecklistSourceRef[];
  requirement_ids: string[];
  review_state: "pending" | "confirmed" | "stale";
  questions: string[];
}
export interface RequirementBoard {
  project_id: string;
  profile_version: string;
  catalog_version: string;
  status: "projected" | "no_requirements";
  scope: {
    material_catalog_version: string;
    selection_mode: string;
    note: string;
  };
  material_items: MaterialBoardItem[];
  attention_items: AttentionBoardItem[];
  summary: {
    requirements_total: number;
    material_items: number;
    material_requirements: number;
    attention_items: number;
    attention_requirements: number;
    material_all_confirmed: number;
    material_pending: number;
    attention_all_confirmed: number;
    attention_pending: number;
  };
}
export type ManifestRole =
  | "contract"
  | "invoice"
  | "acceptance"
  | "announcement"
  | "certificate"
  | "query"
  | "supporting"
  | "other";
export interface ManifestQuantity {
  min: number;
  max: number;
  score_each: number | null;
  score_max: number | null;
}
export interface ManifestEvidence {
  role: ManifestRole;
  required: boolean;
  material_ids: string[];
  note: string | null;
}
export interface ManifestInstance {
  instance_key: string;
  title: string;
  materials: ManifestEvidence[];
}
export interface EvidenceManifest {
  schema_version: "evidence_manifest_v1";
  checklist_item_key: string;
  requirement_ids: string[];
  purpose: "qualification" | "commercial";
  quantity: ManifestQuantity;
  instances: ManifestInstance[];
  notes: string[];
}
export interface ManifestIssue {
  code: string;
  severity: "error" | "warning";
  message: string;
  path: string | null;
}
export interface ResolvedManifestMaterial {
  role: string;
  required: boolean;
  material_ids: string[];
  titles: string[];
  material_types: string[];
  file_ids: string[];
  fact_count: number;
  extraction_state: string;
}
export interface ResolvedManifestInstance {
  instance_key: string;
  title: string;
  materials: ResolvedManifestMaterial[];
  missing_required_roles: string[];
  leaf_material_ids: string[];
  score_state: "full" | "partial" | "none";
  score_points: number | null;
  score_note: string;
}
export interface ManifestSummary {
  instances: number;
  materials: number;
  files: number;
  facts: number;
  missing_required_roles: number;
  score_points: number | null;
  score_max: number | null;
}
export interface EvidenceManifestPreview {
  project_id: string;
  schema_version: string;
  checklist_item_key: string;
  valid: boolean;
  issues: ManifestIssue[];
  manifest: EvidenceManifest;
  instances: ResolvedManifestInstance[];
  summary: ManifestSummary;
  unreferenced_current_material_ids: string[];
}
export type CoverageState = "linked" | "missing" | "not_applicable";
export interface ClassifiedMaterialNode {
  material_id: string;
  title: string;
  material_type: string;
  relation_kind: string;
  member_count: number;
  file_count: number;
  fact_count: number;
}
export interface ChecklistItemCoverage {
  checklist_item_key: string;
  item_no: string;
  stage: "qualification" | "commercial";
  title: string;
  status: string;
  evidence_required: string[];
  coverage_state: CoverageState;
  materials: ClassifiedMaterialNode[];
  note: string;
}
export interface MaterialBucket {
  bucket_key: string;
  title: string;
  note: string;
  materials: ClassifiedMaterialNode[];
}
export interface ClassificationSummary {
  items: number;
  linked_items: number;
  missing_items: number;
  not_applicable_items: number;
  current_materials: number;
  represented_nodes: number;
  linked_nodes: number;
  other_nodes: number;
  unclassified_nodes: number;
}
export interface MaterialClassificationPreview {
  project_id: string;
  schema_version: string;
  items: ChecklistItemCoverage[];
  other_buckets: MaterialBucket[];
  unclassified_material_ids: string[];
  summary: ClassificationSummary;
}
export interface Requirement {
  requirement_id: string;
  revision: number;
  content_hash: string;
  title: string;
  category: string;
  requirement_domain: string;
  handling_type: string;
  phase: string;
  subject_role: string;
  expected_material_types: string[];
  proof_forms: string[];
  conditions: Bag[];
  logic: Json;
  source_refs: Ref[];
  ambiguities: string[];
  review_state: string;
}
export interface Material {
  material_id: string;
  title: string;
  material_type: string;
  labels: string[];
  entity_name: string | null;
  person_name: string | null;
  extraction_state: string;
  artifact_state: string;
  file_ids: string[];
  facts: Bag[];
  questions: string[];
  relation_kind: string;
  group_members: Bag[];
  canonical_member_id: string | null;
  provenance: Bag;
  source_block_ids: string[];
  extraction_job_id: string | null;
}
export interface FailedFolder {
  folder: string | null;
  label?: string;
  file_count?: number;
  code?: string;
  message?: string;
}

export interface Job {
  job_id: string;
  project_id: string;
  created_at?: string;
  kind: string;
  state: string;
  attempt: number;
  parent_job_id: string | null;
  owner_operation_id?: string | null;
  progress: Bag;
  error: Bag | null;
  output?: Bag | null;
  /** Safe selector summary from the activity index; full diagnostics stay in job detail. */
  failed_folders?: FailedFolder[];
}
export interface Operation {
  operation_id: string;
  operation: string;
  state: string;
  job_id: string;
  target_file_id: string | null;
  new_file_ids: string[];
  affected_requirement_ids: string[];
  details: Bag;
  error: Bag | null;
}
export interface Matrix {
  items: Bag[];
  input_revision: number;
  verification_job_id: string | null;
  snapshot_id: string | null;
  coverage: Bag;
  is_simulated: boolean;
  has_stale: boolean;
}
export interface Activity {
  jobs: Job[];
  operations: Operation[];
  history_limit: number;
}
export interface FileDetail {
  file: FileRecord;
  blocks: Bag[];
  issues: string[];
  visual_assets: Bag[];
  page_manifest: Bag[];
  artifacts?: {
    markdown?: { available?: boolean; sha256?: string | null; chars?: number | null; pages?: number | null };
    layout_pdf?: { available?: boolean; sha256?: string | null; origin?: string | null; name?: string | null };
    markdown_pages?: { page_index: number; printed_page_label?: string | null; sha256: string; chars: number; tables: number }[];
    converter?: { name?: string; version?: string; available?: boolean };
  };
}
export interface Capabilities {
  ai_provider: string;
  is_simulated: boolean;
  material_multimodal: string;
  [key: string]: string | boolean;
}
