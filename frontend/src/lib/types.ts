export type Locale = "en" | "zh-CN";
export type BillingRegion = "INTL_USD" | "CN_CNY";
export type PlanTier = "FREE" | "EXPORTER" | "FORWARDER" | "ENTERPRISE";
export type UserRole = "ADMIN" | "MEMBER";
export type DocType = "CI" | "PL" | "BL" | "PO" | "LC";
export type Severity = "P0" | "P1" | "INFO" | "PASS" | "SKIPPED";
export type FindingStatus = "OPEN" | "RESOLVED_PARSER" | "CONFIRMED_DEFECT" | "WAIVED";
export type AuditOutcome = "PASS" | "WARN" | "CRITICAL" | "REVIEW_REQUIRED";
export type CoverageStatus = "COMPLETE" | "PARTIAL" | "UNREADABLE";

export interface WorkspaceDTO {
  id: string;
  name: string;
  billing_region: BillingRegion;
  plan_tier: PlanTier;
  retention_days: number;
}

export interface UserDTO {
  id: string;
  email: string;
  role: UserRole;
  locale: Locale;
  workspace: WorkspaceDTO;
}

export interface PdfNormRect {
  kind: "pdf_rect";
  document_id?: string;
  doc_type?: string;
  page: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface ExcelCellRef {
  kind: "excel_cell";
  document_id?: string;
  doc_type?: string;
  sheet: string;
  row: number;
  col: number;
}

export type SourceAnchor = PdfNormRect | ExcelCellRef;

export interface CorrectionTargetDTO {
  document_id?: string;
  doc_type: string;
  editable: boolean;
  field_path: string;
  field: string;
  row_index?: number;
  line_no?: number;
  label_en: string;
  label_zh: string;
  value_type: string;
  unit?: string;
  current_value?: string;
  location_label?: string;
}

export interface DocumentCoverageDTO {
  document_id?: string;
  doc_type: string;
  status?: CoverageStatus | string;
  extracted_lines?: number;
  missing_fields?: string[];
  note_en?: string;
  note_zh?: string;
}

export interface AmbiguousDateDTO {
  doc_type: string;
  field: string;
  raw: string;
  candidates: string[];
  label_en?: string;
  label_zh?: string;
}

export interface UploadedDocumentDTO {
  id: string;
  doc_type: DocType;
  original_filename: string;
  sha256_hash: string;
  file_size_bytes?: number;
  page_count: number;
  sheet_names: string[];
  sheet_selector?: string | null;
  page_range?: string | null;
  parse_tier: "L1" | "L2" | "SKIPPED" | "REJECTED" | "PENDING";
  gate_status: string;
  gate_error_code?: string | null;
  is_external_readonly: boolean;
  wiped?: boolean;
}

export interface DiffSegment {
  op: string;
  a: string;
  b: string;
}

export interface RuleFindingDTO {
  id: string;
  rule_id: string;
  category: string;
  severity: Severity;
  status: FindingStatus;
  title_key: string;
  waivable: boolean;
  requires_human_review: boolean;
  summary_en?: string;
  summary_zh?: string;
  detail_json: Record<string, unknown>;
  anchors_json: SourceAnchor[];
  source_doc_types: string[];
}

export interface FindingGroupDTO {
  rule_id: string;
  collapsed: boolean;
  hit_count: number;
  hint_key: string | null;
  children: RuleFindingDTO[];
}

export interface WipeReceiptDTO {
  receipt_id: string;
  trigger_mode: string;
  document_hashes: Array<{ doc_type: string; sha256_hash: string }>;
  wiped_at: string;
  receipt_expires_at: string;
}

export interface AuditSummaryDTO {
  buyer_name?: string;
  overall_status?: "PASS" | "WARN" | "FAIL";
  audit_outcome?: AuditOutcome;
  coverage_status?: CoverageStatus;
  coverage?: DocumentCoverageDTO[];
  ambiguous_dates?: AmbiguousDateDTO[];
  p0_count?: number;
  p1_count?: number;
  info_count?: number;
  pass_count?: number;
  skipped_count?: number;
  doc_count?: number;
  wiped?: boolean;
}

export interface AmendmentNoticeDTO {
  shipment_ref: string;
  lang: "en" | "zh" | "bilingual";
  item_count: number;
  white_label: boolean;
  footer_brand_mode?: "WHITE_LABEL" | "BRANDED";
  text: string;
  sections?: RuleFindingDTO[];
}

export interface AuditDetailDTO {
  id: string;
  is_demo: boolean;
  readonly: boolean;
  reference_no: string;
  buyer_name?: string;
  trade_mode: "TT" | "LC";
  lc_tolerance_pct: string;
  status: string;
  revision: number;
  summary: AuditSummaryDTO;
  bound_master_party_id?: string | null;
  bound_master_removed?: boolean;
  human_verified_at?: string | null;
  exported_at?: string | null;
  expires_at?: string | null;
  wiped_at?: string | null;
  created_at?: string;
  documents: UploadedDocumentDTO[];
  findings: RuleFindingDTO[];
  groups: FindingGroupDTO[];
  amendments?: Record<"en" | "zh" | "bilingual", AmendmentNoticeDTO>;
  wipe_receipt: WipeReceiptDTO | null;
}

export interface AuditListItemDTO {
  id: string;
  reference_no: string;
  buyer_name: string;
  trade_mode: "TT" | "LC";
  status: string;
  audit_outcome?: AuditOutcome;
  coverage_status?: CoverageStatus;
  p0_count: number;
  p1_count: number;
  pass_count: number;
  doc_count: number;
  exported_at?: string | null;
  expires_at: string | null;
  wiped_at: string | null;
  created_at: string;
}

export interface AuditListResponseDTO {
  total: number;
  page: number;
  page_size: number;
  status_counts: Record<string, number>;
  items: AuditListItemDTO[];
}

export interface ExcelPreviewCell {
  row: number;
  col: number;
  col_letter: string;
  a1: string;
  raw_text: string;
  value: string;
  is_merged_fill: boolean;
  cell_error: string | null;
}

export interface ExcelPreviewRow {
  row: number;
  cells: ExcelPreviewCell[];
}

export interface ExcelSheetPreviewDTO {
  filename: string;
  sheets: string[];
  active_sheet: string;
  frozen_header_row: number;
  row_count: number;
  col_count: number;
  rows: ExcelPreviewRow[];
}

export interface MasterPartyDTO {
  id: string;
  party_role: "SHIPPER" | "CONSIGNEE" | "NOTIFY";
  canonical_name: string;
  canonical_address: string;
  source: "AUTO_PROMOTED" | "MANUAL";
  verified?: boolean;
  source_audit_id: string | null;
  source_audit_ref?: string | null;
  last_reviewed_at?: string | null;
  created_at: string;
}

export interface MasterHsCodeDTO {
  id: string;
  hs_code: string;
  description: string;
  source: "AUTO_PROMOTED" | "MANUAL";
  verified?: boolean;
  source_audit_id: string | null;
  source_audit_ref?: string | null;
  last_reviewed_at?: string | null;
  created_at: string;
}

export interface PlanOptionDTO {
  tier: PlanTier;
  plan_code: string;
  currency: "USD" | "CNY";
  monthly_price: number;
  audits_limit: number;
  l2_pages_limit: number;
  seats_limit: number;
}

export interface QuotaSettingsDTO {
  workspace_id: string;
  workspace_name: string;
  role: UserRole;
  billing_region: BillingRegion;
  currency: "USD" | "CNY";
  plan_tier: PlanTier;
  retention_days: number;
  period_ym: string;
  audits_used: number;
  audits_limit: number;
  effective_audit_cap: number;
  usage_pct: number;
  in_elastic_buffer: boolean;
  quota_exhausted: boolean;
  l2_pages_used: number;
  l2_pages_limit: number;
  seats_limit: number;
  checkout_mode: "mor" | "reservation";
  l2_available: boolean;
  l2_engine?: string;
  plans: PlanOptionDTO[];
}

export interface RetentionImpactDTO {
  retention_days: number;
  eligible_immediately_count: number;
  total_active_audits: number;
}

export interface WipeAllResponseDTO {
  wiped_count: number;
  wiped_audit_ids?: string[];
  skipped_parsing_count?: number;
  skipped_parsing_ids?: string[];
}

export interface WipeLogEntryDTO {
  id: string;
  audit_id: string;
  trigger_mode: string;
  document_hashes: Array<{ doc_type: string; sha256_hash: string }>;
  wiped_at: string;
  receipt_expires_at: string;
}
