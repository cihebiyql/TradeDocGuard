"""Email-ready three-mode (EN / zh-CN / bilingual) amendment notice generator (P0-05).

Features:
- Separates confirmed corrections ('CONFIRMED_DEFECT' / 'CONFIRMED_DOC_DEFECT') from
  items requiring verification ('OPEN' P0/P1) so unconfirmed findings never read as
  definitive commands to change an original document.
- Strictly excludes RESOLVED_PARSER and WAIVED items.
- Preserves operator's `suggested_value`, `amendment_note`, `target_doc_type`, and exact
  source location ('CI · P1', 'PL · Packing List!G10', etc.) across all 3 language modes.
- Guarantees ZH purity: never leaks English summary prose or Python repr into ZH notices.
"""

from __future__ import annotations

from typing import Any, Literal

AmendmentLang = Literal["en", "zh", "bilingual"]

CONFIRMED_STATUSES: frozenset[str] = frozenset({"CONFIRMED_DEFECT", "CONFIRMED_DOC_DEFECT"})
EXCLUDED_STATUSES: frozenset[str] = frozenset({"RESOLVED_PARSER", "WAIVED"})

RULE_LABELS: dict[str, tuple[str, str]] = {
    "R00": ("Document Layout / Formula Review Required", "单据版式或公式异常，需人工复核"),
    "R01": ("Invoice Line Amount Mismatch", "商业发票明细行金额算术不符"),
    "R02": ("Invoice Grand Total Mismatch", "商业发票总额加总不符"),
    "R03": ("Packing List Total Cartons Mismatch", "装箱单总箱数加总不符"),
    "R04": ("Packing List Total Gross Weight Mismatch", "装箱单总毛重加总不符"),
    "R05": ("Packing List Total Net Weight Mismatch", "装箱单总净重加总不符"),
    "R06": ("Packing List Total Volume (CBM) Mismatch", "装箱单总体积加总不符"),
    "R07": ("Invoice vs Packing List Quantity Mismatch", "商业发票与装箱单总数量不符"),
    "R08": ("Invoice Total Exceeds L/C or PO Limit", "发票总额超出信用证或订单上限"),
    "R09": ("Row Net Weight Exceeds Gross Weight", "明细行净重大于毛重（重量倒挂）"),
    "R10": ("Document Total Net Weight Exceeds Gross Weight", "单内总净重大于总毛重"),
    "R11": ("Non-Positive or Invalid Numeric Field", "数量、单价或重量出现负数或异常零值"),
    "R12": ("Invalid or Mixed Currency Code", "币种不符合 ISO 4217 或单内混用"),
    "R13": ("Invalid Incoterms 2020 or HS Code Format", "贸易术语非 Incoterms 2020 或 HS 编码格式异常"),
    "R14": ("Cross-Document Package / Carton Count Mismatch", "跨单总箱数或包装单位不一致"),
    "R15": ("Cross-Document Gross Weight Mismatch", "跨单总毛重不一致"),
    "R16": ("Cross-Document Net Weight Mismatch", "跨单总净重不一致"),
    "R17": ("Cross-Document Volume (CBM) Mismatch", "跨单总体积不一致"),
    "R18": ("Port of Loading / Discharge Mismatch", "起运港或目的港跨单不一致"),
    "R19": ("Goods Description Consistency Alert", "货品描述跨单不一致"),
    "R20": ("Incoterms / Freight Terms Conflict", "贸易术语跨单冲突或与运费条款矛盾"),
    "R21": ("Cross-Document Currency Mismatch", "跨单币种不一致"),
    "R22": ("Shipping Marks or Invoice Reference Mismatch", "唛头或发票号交叉引用不一致"),
    "R23": ("Shipper Details Mismatch", "发货人抬头或地址不一致"),
    "R24": ("Consignee Details Mismatch", "收货人抬头或地址不一致"),
    "R25": ("Notify Party Details Mismatch", "通知人抬头或地址不一致"),
    "R26": ("L/C Number Character Mismatch", "信用证号跨单逐字符不一致"),
    "R27": ("Invoice Date After On-Board Date (UCP 600 Check)", "发票日晚于装船日（请核对交单要求）"),
    "R28": ("On-Board Date Later Than L/C Latest Shipment Date", "装船日晚于信用证最晚装运期"),
    "R29": ("Presentation / Shipment Exceeds L/C Expiry", "装船日或交单期超出信用证效期"),
    "R30": ("Antedated B/L or Abnormal Document Date", "提单签发日倒签或单证日期异常"),
}

_DOC_NAMES_EN: dict[str, str] = {
    "CI": "Commercial Invoice (CI)",
    "PL": "Packing List (PL)",
    "BL": "Draft Bill of Lading (BL)",
    "LC": "Letter of Credit (LC)",
    "PO": "Purchase Order (PO)",
}

_DOC_NAMES_ZH: dict[str, str] = {
    "CI": "商业发票（CI）",
    "PL": "装箱单（PL）",
    "BL": "提单草稿（BL）",
    "LC": "信用证（LC）",
    "PO": "采购订单（PO）",
}


def _col_to_letters(col: int) -> str:
    chars: list[str] = []
    n = col
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def _get_finding_status(f: dict[str, Any]) -> str:
    return str(f.get("resolution_status") or f.get("status") or "OPEN").strip().upper()


def _format_anchor(anchor: dict[str, Any], doc_type: str | None = None) -> str | None:
    if not isinstance(anchor, dict):
        return None
    kind = anchor.get("kind")
    prefix = f"{doc_type} · " if doc_type else ""
    if kind == "excel_cell":
        sheet = anchor.get("sheet") or "Sheet1"
        row = int(anchor.get("row") or 1)
        col = int(anchor.get("col") or 1)
        return f"{prefix}{sheet}!{_col_to_letters(col)}{row}"
    if kind == "pdf_rect":
        page = int(anchor.get("page") or 1)
        return f"{prefix}P{page}"
    return None


def _extract_source_location(f: dict[str, Any], detail: dict[str, Any], target_doc: str | None) -> str | None:
    explicit = f.get("source_location") or detail.get("source_location")
    if explicit and str(explicit).strip():
        return str(explicit).strip()

    # Check correction_targets for exact matched target location first
    targets = detail.get("correction_targets")
    if isinstance(targets, list) and targets:
        locs: list[str] = []
        for t in targets:
            if not isinstance(t, dict):
                continue
            if target_doc and t.get("doc_type") and str(t["doc_type"]).upper() != target_doc:
                continue
            loc = t.get("location_label")
            if loc and loc not in locs:
                locs.append(str(loc))
        if locs:
            return ", ".join(locs[:2])

    # Derive from anchors_json + source_doc_types
    anchors = f.get("anchors_json") or f.get("anchors") or []
    src_types = f.get("source_doc_types") or f.get("source_doc_types_json") or []
    if isinstance(anchors, list) and anchors:
        formatted: list[str] = []
        for idx, anc in enumerate(anchors[:3]):
            dt = target_doc if (target_doc and len(anchors) == 1) else (src_types[idx] if idx < len(src_types) else target_doc)
            loc = _format_anchor(anc, str(dt) if dt else None)
            if loc and loc not in formatted:
                formatted.append(loc)
        if formatted:
            return ", ".join(formatted)
    return target_doc


def _synthesize_zh_summary(rid: str, detail: dict[str, Any]) -> str:
    """Build a pure Chinese summary from structured values whenever `summary_zh` is absent.

    NEVER falls back to English `detail["summary"]` prose!
    """
    _, zh_lbl = RULE_LABELS.get(rid, (rid, f"规则 {rid} 核对不符"))
    lno = detail.get("line_no")
    if rid == "R01" and detail.get("expected") is not None and detail.get("stated") is not None:
        return (
            f"商业发票第 {lno or '?'} 行原件列明金额 {detail['stated']}，"
            f"按数量 {detail.get('qty', '?')} × 单价 {detail.get('unit_price', '?')} 计算应为 {detail['expected']}，"
            f"相差 {detail.get('diff', '?')}。"
        )
    if rid == "R02" and detail.get("expected_total") is not None and detail.get("stated_grand_total") is not None:
        return (
            f"商业发票总额列明 {detail['stated_grand_total']}，"
            f"明细加总结果应为 {detail['expected_total']}，相差 {detail.get('diff', '?')}。"
        )
    if rid == "R09" and detail.get("nw") is not None and detail.get("gw") is not None:
        return f"第 {lno or '?'} 行净重（{detail['nw']}）与毛重（{detail['gw']}）存在物理倒挂或非正值，请核对。"
    if rid == "R14" and isinstance(detail.get("values"), dict):
        vals = "，".join(f"{_DOC_NAMES_ZH.get(k, k)}为 {v}" for k, v in detail["values"].items())
        return f"各单据总箱数不一致：{vals}。"
    if rid in ("R23", "R24", "R25") and isinstance(detail.get("values"), dict):
        vals = "；".join(f"{_DOC_NAMES_ZH.get(k, k)}：{v}" for k, v in detail["values"].items())
        return f"{zh_lbl}（{vals}）。"
    if lno is not None:
        return f"{zh_lbl}（第 {lno} 行），请对照原件核实。"
    return f"{zh_lbl}，请对照原件核实。"


def _get_summary(f: dict[str, Any], detail: dict[str, Any], rid: str, lang: Literal["en", "zh"]) -> str:
    if lang == "zh":
        zh = f.get("summary_zh") or detail.get("summary_zh")
        if zh and str(zh).strip():
            return str(zh).strip()
        return _synthesize_zh_summary(rid, detail)

    en = f.get("summary_en") or detail.get("summary_en") or detail.get("summary") or detail.get("message")
    if en and str(en).strip() and not str(en).strip().startswith("[{"):
        return str(en).strip()
    en_lbl, _ = RULE_LABELS.get(rid, (rid, rid))
    return f"{en_lbl}. Please verify against the original document."


def _render_item_lines(
    idx: int,
    f: dict[str, Any],
    *,
    lang: AmendmentLang,
    is_confirmed: bool,
) -> list[str]:
    rid = str(f.get("rule_id", "")).strip()
    sev = str(f.get("severity", "P0")).strip().upper()
    en_lbl, zh_lbl = RULE_LABELS.get(rid, (rid, rid))
    detail = f.get("detail_json") or {}
    if not isinstance(detail, dict):
        detail = {}

    raw_target = f.get("target_doc_type") or detail.get("target_doc_type")
    if not raw_target:
        src_types = f.get("source_doc_types") or f.get("source_doc_types_json") or []
        raw_target = src_types[0] if src_types else None
    target_doc = str(raw_target).strip().upper() if raw_target else None

    suggested = f.get("suggested_value")
    if suggested is None:
        suggested = detail.get("suggested_value")
    suggested_str = str(suggested).strip() if (suggested is not None and str(suggested).strip()) else None

    note = f.get("amendment_note")
    if note is None:
        note = detail.get("amendment_note")
    note_str = str(note).strip() if (note is not None and str(note).strip()) else None

    location = _extract_source_location(f, detail, target_doc)
    en_sum = _get_summary(f, detail, rid, "en")
    zh_sum = _get_summary(f, detail, rid, "zh")

    out: list[str] = []
    if lang == "en":
        doc_tag = _DOC_NAMES_EN.get(target_doc, target_doc) if target_doc else "Shipment Document"
        action_prefix = "Please revise" if is_confirmed else "Please verify"
        out.append(f"{idx}. [{sev} | {rid}] {doc_tag} — {en_lbl} ({action_prefix})")
        if location:
            out.append(f"   Location: {location}")
        out.append(f"   Finding: {en_sum}")
        if suggested_str:
            out.append(f"   Requested correction: {suggested_str}")
        if note_str:
            out.append(f"   Note: {note_str}")
        elif not is_confirmed:
            out.append("   Action: Please confirm the correct figure/text and advise if an amended document is needed.")
    elif lang == "zh":
        doc_tag = _DOC_NAMES_ZH.get(target_doc, target_doc) if target_doc else "出口单证"
        action_prefix = "请修改" if is_confirmed else "请核实确认"
        out.append(f"{idx}. [{sev} | {rid}] {doc_tag} — {zh_lbl}（{action_prefix}）")
        if location:
            out.append(f"   原件位置：{location}")
        out.append(f"   差异说明：{zh_sum}")
        if suggested_str:
            out.append(f"   建议修改为：{suggested_str}")
        if note_str:
            out.append(f"   备注说明：{note_str}")
        elif not is_confirmed:
            out.append("   处理建议：请对照原件核实正确内容，确认无误后再安排修改。")
    else:
        doc_tag_en = _DOC_NAMES_EN.get(target_doc, target_doc) if target_doc else "Document"
        doc_tag_zh = _DOC_NAMES_ZH.get(target_doc, target_doc) if target_doc else "单证"
        out.append(f"{idx}. [{sev} | {rid}] {doc_tag_en} / {doc_tag_zh} — {en_lbl} / {zh_lbl}")
        if location:
            out.append(f"   Location / 原件位置: {location}")
        out.append(f"   EN: {en_sum}")
        out.append(f"   中文：{zh_sum}")
        if suggested_str:
            out.append(f"   Requested correction / 建议修改为: {suggested_str}")
        if note_str:
            out.append(f"   Note / 备注说明: {note_str}")
        elif not is_confirmed:
            out.append("   Action / 建议: Please verify and confirm before revising. / 请先核实确认后再安排修改。")
    return out


def generate_amendment_notice(
    *,
    shipment_ref: str,
    findings: list[dict[str, Any]],
    lang: AmendmentLang = "bilingual",
    plan_tier: str = "FREE",
) -> dict[str, Any]:
    """Assemble natural, email-ready amendment notice separated into Confirmed Corrections & Items to Verify."""
    confirmed: list[dict[str, Any]] = []
    to_verify: list[dict[str, Any]] = []

    for f in findings:
        sev = str(f.get("severity") or "").upper()
        st = _get_finding_status(f)
        if st in EXCLUDED_STATUSES:
            continue
        if sev not in ("P0", "P1"):
            continue
        if st in CONFIRMED_STATUSES:
            confirmed.append(f)
        elif st == "OPEN":
            to_verify.append(f)

    total_items = len(confirmed) + len(to_verify)
    white_label = plan_tier.upper() in ("FORWARDER", "ENTERPRISE")
    lines: list[str] = []

    if lang == "en":
        lines.append(f"Subject: Document Amendment & Verification Request - {shipment_ref}")
        lines.append("")
        lines.append("Dear Team,")
        lines.append("Before B/L release and bank presentation, please review the following items:")
    elif lang == "zh":
        lines.append(f"主题：出口单证勘误与核对清单 - {shipment_ref}")
        lines.append("")
        lines.append("您好，")
        lines.append("提单确认及交单前核对出以下差异，请按分类协助修改或确认：")
    else:
        lines.append(f"Subject / 主题: Document Amendment Request / 出口单证勘误与核对清单 - {shipment_ref}")
        lines.append("")
        lines.append("Dear Team / 您好，")
        lines.append("Please review the items below before B/L release or bank presentation / 提单确认及交单前请协助核对以下事项：")

    lines.append("")
    if total_items == 0:
        if lang == "en":
            lines.append("No open document defects requiring amendment.")
        elif lang == "zh":
            lines.append("当前无需要发出勘误修改的原件不符点。")
        else:
            lines.append("No open document defects requiring amendment. / 当前无待发勘误的原件不符点。")
    else:
        running_idx = 1
        if confirmed:
            if lang == "en":
                lines.append("== Confirmed Corrections (Please Revise) ==")
            elif lang == "zh":
                lines.append("【已确认，请修改】")
            else:
                lines.append("== Confirmed Corrections / 已确认，请修改 ==")
            for f in confirmed:
                lines.extend(_render_item_lines(running_idx, f, lang=lang, is_confirmed=True))
                lines.append("")
                running_idx += 1

        if to_verify:
            if lang == "en":
                lines.append("== Items to Verify (Please Confirm) ==")
            elif lang == "zh":
                lines.append("【待核实，请确认】")
            else:
                lines.append("== Items to Verify / 待核实，请确认 ==")
            for f in to_verify:
                lines.extend(_render_item_lines(running_idx, f, lang=lang, is_confirmed=False))
                lines.append("")
                running_idx += 1

        if lang == "en":
            lines.append("Please send back the revised document(s) or confirm the items above at your earliest convenience. Thank you.")
        elif lang == "zh":
            lines.append("麻烦尽快确认上述内容并回传修改后的单据，感谢配合！")
        else:
            lines.append("Please confirm and share the revised document(s) at your earliest convenience. / 请尽快确认并回传修改后的单据，感谢配合！")

    if not white_label:
        lines.append("")
        lines.append("---")
        if lang == "en":
            lines.append("Generated by TradeDocGuard (Export Document Pre-Check)")
        elif lang == "zh":
            lines.append("由 TradeDocGuard 生成（出口单证预检）")
        else:
            lines.append("Generated by TradeDocGuard / 由 TradeDocGuard 生成")

    return {
        "shipment_ref": shipment_ref,
        "lang": lang,
        "item_count": total_items,
        "confirmed_count": len(confirmed),
        "verify_count": len(to_verify),
        "white_label": white_label,
        "text": "\n".join(lines),
    }
