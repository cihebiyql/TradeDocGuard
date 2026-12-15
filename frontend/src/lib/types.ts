export type Locale = "en" | "zh-CN";
export type BillingRegion = "INTL_USD" | "CN_CNY";
export type PlanTier = "FREE" | "EXPORTER" | "FORWARDER" | "ENTERPRISE";
export type UserRole = "ADMIN" | "MEMBER";
export type DocType = "CI" | "PL" | "BL" | "PO" | "LC";
export type Severity = "P0" | "P1" | "INFO" | "PASS" | "SKIPPED";
export type FindingStatus = "OPEN" | "RESOLVED_PARSER" | "CONFIRMED_DEFECT" | "WAIVED";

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
  page: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface ExcelCellRef {
  kind: "excel_cell";
  sheet: string;
  row: number;
  col: number;
}

export type SourceAnchor = PdfNormRect | ExcelCellRef;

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
  p0_count: number;
  p1_count: number;
  pass_count: number;
  doc_count: number;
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
  source_audit_id: string | null;
  created_at: string;
}

export interface MasterHsCodeDTO {
  id: string;
  hs_code: string;
  description: string;
  source: "AUTO_PROMOTED" | "MANUAL";
  source_audit_id: string | null;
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
  plans: PlanOptionDTO[];
}

export interface WipeLogEntryDTO {
  id: string;
  audit_id: string;
  trigger_mode: string;
  document_hashes: Array<{ doc_type: string; sha256_hash: string }>;
  wiped_at: string;
  receipt_expires_at: string;
}
