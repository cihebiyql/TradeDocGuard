export type RuleCategory = "ARITHMETIC" | "PHYSICAL" | "CROSS_DOC" | "ENTITY_DIFF" | "DATE_LOGIC";

export interface RuleCatalogEntry {
  id: string;
  category: RuleCategory;
  severity: "P0" | "P1";
  en: string;
  zh: string;
  formula: string;
}

export const RULES_CATALOG: RuleCatalogEntry[] = [
  // ARITHMETIC (8)
  { id: "R01", category: "ARITHMETIC", severity: "P0", en: "CI Line Arithmetic", zh: "商业发票明细行算术核验", formula: "|qty × unit_price - line_total| ≤ 0.02" },
  { id: "R02", category: "ARITHMETIC", severity: "P0", en: "CI Grand Total Sum", zh: "商业发票总额加总核验", formula: "|Σline_total + charges - discounts - total| ≤ 0.05" },
  { id: "R03", category: "ARITHMETIC", severity: "P0", en: "PL Total Cartons Sum", zh: "装箱单总箱数精确加总", formula: "Σrow_cartons == stated_total_cartons" },
  { id: "R04", category: "ARITHMETIC", severity: "P0", en: "PL Total Gross Weight Sum", zh: "装箱单总毛重加总核验", formula: "|Σrow_gw - stated_total_gw| ≤ 0.10 kg" },
  { id: "R05", category: "ARITHMETIC", severity: "P0", en: "PL Total Net Weight Sum", zh: "装箱单总净重加总核验", formula: "|Σrow_nw - stated_total_nw| ≤ 0.10 kg" },
  { id: "R06", category: "ARITHMETIC", severity: "P1", en: "PL Total Volume (CBM) Sum", zh: "装箱单总体积加总核验", formula: "|Σrow_cbm - stated_total_cbm| ≤ 0.05 CBM" },
  { id: "R07", category: "ARITHMETIC", severity: "P0", en: "CI vs PL Total Quantity", zh: "发票与箱单总数量一致", formula: "norm_qty(CI) == norm_qty(PL)" },
  { id: "R08", category: "ARITHMETIC", severity: "P0", en: "CI Total ≤ L/C or PO Cap", zh: "发票总额不超信用证/订单上限", formula: "ci_total ≤ cap × (1 + tolerance)" },

  // PHYSICAL (5)
  { id: "R09", category: "PHYSICAL", severity: "P0", en: "Row Net Weight ≤ Gross Weight", zh: "逐行净重不大于毛重（物理刚性）", formula: "0 < row.nw ≤ row.gw" },
  { id: "R10", category: "PHYSICAL", severity: "P0", en: "Document Total NW ≤ Total GW", zh: "单内总净重不大于总毛重", formula: "0 < total_nw ≤ total_gw" },
  { id: "R11", category: "PHYSICAL", severity: "P0", en: "Positive & Non-Zero Fields", zh: "数量/单价/重量正值校验（赠品豁免）", formula: "fields > 0 (FOC unit_price=0 exempt)" },
  { id: "R12", category: "PHYSICAL", severity: "P0", en: "ISO 4217 Currency & Uniqueness", zh: "ISO 4217 合法币种与单内唯一性", formula: "currency ∈ ISO4217 & unique per doc" },
  { id: "R13", category: "PHYSICAL", severity: "P1", en: "Incoterms 2020 & HS Format", zh: "Incoterms 2020 术语与 HS 6-10 位校验", formula: "term ∈ 11 rules; HS ∈ [6..10] digits" },

  // CROSS_DOC (9)
  { id: "R14", category: "CROSS_DOC", severity: "P0", en: "Cross-Doc Cartons & Package Unit", zh: "跨单总箱数与包装单位一致", formula: "CI == PL == Draft B/L cartons & unit" },
  { id: "R15", category: "CROSS_DOC", severity: "P0", en: "Cross-Doc Gross Weight (kg/lbs)", zh: "跨单总毛重一致（支持 kg/lbs 换算）", formula: "max_diff(CI, PL, B/L GW) ≤ 0.50 kg" },
  { id: "R16", category: "CROSS_DOC", severity: "P0", en: "Cross-Doc Net Weight", zh: "跨单总净重一致（提单省略自动跳过）", formula: "max_diff(NW) ≤ 0.50 kg" },
  { id: "R17", category: "CROSS_DOC", severity: "P1", en: "Cross-Doc Volume (CBM)", zh: "跨单总体积一致", formula: "max_diff(CBM) ≤ 0.05 CBM" },
  { id: "R18", category: "CROSS_DOC", severity: "P0", en: "POL & POD Normalization Match", zh: "起运港（POL）与目的港（POD）一致", formula: "norm_port(CI, PL, B/L, L/C)" },
  { id: "R19", category: "CROSS_DOC", severity: "P1", en: "Goods Description (UCP 600)", zh: "货描与品名一致性（UCP 600 统称放行）", formula: "CI↔PL align; B/L general desc non-contradictory" },
  { id: "R20", category: "CROSS_DOC", severity: "P0", en: "Incoterms & Freight Coherence", zh: "贸易术语跨单一致与运费条款自洽", formula: "FOB↔COLLECT; CIF/CFR↔PREPAID" },
  { id: "R21", category: "CROSS_DOC", severity: "P0", en: "Cross-Doc Currency Match", zh: "商业发票与信用证/订单币种一致", formula: "CI.currency == L/C.currency" },
  { id: "R22", category: "CROSS_DOC", severity: "P1", en: "Shipping Marks & Invoice Ref", zh: "麦头主体一致与发票号交叉引用", formula: "marks & invoice_no aligned" },

  // ENTITY_DIFF (4)
  { id: "R23", category: "ENTITY_DIFF", severity: "P0", en: "Shipper Two-Layer Diff", zh: "发货人（Shipper）双层字符比对", formula: "35-char wrap=INFO; token drift=P0" },
  { id: "R24", category: "ENTITY_DIFF", severity: "P0", en: "Consignee Strict Diff + Master Baseline", zh: "收货人（Consignee）严苛比对+主数据基线", formula: "Catches Pvt Ltd vs Private Limited & zip" },
  { id: "R25", category: "ENTITY_DIFF", severity: "P0", en: "Notify Party & SAME AS CONSIGNEE", zh: "通知人比对与 SAME AS CONSIGNEE 归一", formula: "Semantic expansion + token strict diff" },
  { id: "R26", category: "ENTITY_DIFF", severity: "P0", en: "L/C No. Strict Character Match", zh: "信用证号逐字符比对（防 0/O、1/I）", formula: "Exact char-by-char equality" },

  // DATE_LOGIC (4)
  { id: "R27", category: "DATE_LOGIC", severity: "P1", en: "Invoice Date vs On-Board (UCP 600)", zh: "发票日晚于装船日预警（可豁免）", formula: "UCP 600 P1 waivable amber alert" },
  { id: "R28", category: "DATE_LOGIC", severity: "P0", en: "On-Board ≤ L/C Latest Shipment", zh: "装船日不晚于信用证最晚装运期", formula: "on_board_date ≤ lc.latest_shipment_date" },
  { id: "R29", category: "DATE_LOGIC", severity: "P0", en: "L/C Expiry & 21-Day Presentation", zh: "装船日与交单期不超信用证效期", formula: "presentation ≤ min(expiry, onboard + days)" },
  { id: "R30", category: "DATE_LOGIC", severity: "P1", en: "Antedated B/L & Future/Year Typo", zh: "提单倒签预警与跨年/未来超30天错打", formula: "issue ≥ onboard; date ≤ today + 30d" },
];

export function getRuleLabel(ruleId: string, locale: "en" | "zh-CN"): string {
  const entry = RULES_CATALOG.find((r) => r.id === ruleId);
  if (!entry) return ruleId;
  return locale === "zh-CN" ? `${entry.id} · ${entry.zh}` : `${entry.id} · ${entry.en}`;
}
