"""Three-mode (EN / zh-CN / bilingual) amendment list generator.

Strictly excludes PARSER_FIX resolved items so only genuine document defects (OPEN P0/P1 & CONFIRMED_DEFECT)
enter the amendment notice sent to freight forwarders or suppliers.
"""

from __future__ import annotations

from typing import Any, Literal

AmendmentLang = Literal["en", "zh", "bilingual"]

RULE_LABELS: dict[str, tuple[str, str]] = {
    "R01": ("CI Line Arithmetic Mismatch", "商业发票明细行金额算术不符"),
    "R02": ("CI Grand Total Mismatch", "商业发票总额加总不符"),
    "R03": ("PL Total Cartons Sum Mismatch", "装箱单总箱数加总不符"),
    "R04": ("PL Total Gross Weight Mismatch", "装箱单总毛重加总不符"),
    "R05": ("PL Total Net Weight Mismatch", "装箱单总净重加总不符"),
    "R06": ("PL Total Volume (CBM) Mismatch", "装箱单总体积加总不符"),
    "R07": ("CI vs PL Total Quantity Mismatch", "发票与箱单总数量不符"),
    "R08": ("CI Total Exceeds L/C or PO Cap", "发票总额超出信用证或订单上限"),
    "R09": ("Row Net Weight Exceeds Gross Weight", "明细行净重大于毛重（物理倒挂）"),
    "R10": ("Document Total Net Weight Exceeds Gross Weight", "单内总净重大于总毛重"),
    "R11": ("Non-Positive Numeric Field", "数量/单价/重量出现负数或异常零值"),
    "R12": ("Invalid or Mixed Currency Code", "币种非合法 ISO 4217 或单内混用"),
    "R13": ("Invalid Incoterms 2020 or HS Code Format", "贸易术语非 Incoterms 2020 或 HS 编码格式异常"),
    "R14": ("Cross-Document Total Cartons / Package Mismatch", "跨单总箱数或包装单位不一致"),
    "R15": ("Cross-Document Gross Weight Mismatch", "跨单总毛重不一致"),
    "R16": ("Cross-Document Net Weight Mismatch", "跨单总净重不一致"),
    "R17": ("Cross-Document Volume (CBM) Mismatch", "跨单总体积不一致"),
    "R18": ("Port of Loading / Discharge Mismatch", "起运港或目的港跨单不一致"),
    "R19": ("Goods Description Consistency Alert", "货描与品名跨单不一致或存在矛盾"),
    "R20": ("Incoterms / Freight Terms Conflict", "贸易术语跨单冲突或与运费条款矛盾"),
    "R21": ("Cross-Document Currency Mismatch", "跨单币种不一致"),
    "R22": ("Shipping Marks or Invoice Reference Mismatch", "麦头或发票号交叉引用不一致"),
    "R23": ("Shipper Name/Address Substantive Drift", "发货人抬头或地址存在实质字符漂移"),
    "R24": ("Consignee Name/Address Substantive Drift", "收货人抬头或地址存在实质字符漂移"),
    "R25": ("Notify Party Substantive Drift", "通知人信息存在实质字符漂移"),
    "R26": ("L/C Number Strict Character Mismatch", "信用证号跨单逐字符不一致"),
    "R27": ("Invoice Date Later Than On-Board Date (UCP 600 Review)", "发票日晚于装船日（UCP 600 需人工复核）"),
    "R28": ("On-Board Date Later Than L/C Latest Shipment Date", "装船日晚于信用证最晚装运期"),
    "R29": ("Presentation / Shipment Exceeds L/C Expiry", "装船日或交单期超出信用证效期"),
    "R30": ("Antedated B/L or Abnormal Future/Year Date", "提单倒签预警或单证年份/未来日期异常"),
}


def generate_amendment_notice(
    *,
    shipment_ref: str,
    findings: list[dict[str, Any]],
    lang: AmendmentLang = "bilingual",
    plan_tier: str = "FREE",
) -> dict[str, Any]:
    """Assemble plain-text amendment list ready for Email / WeChat / WhatsApp."""
    # Only include active document defects: OPEN (P0/P1) or CONFIRMED_DEFECT; exclude RESOLVED_PARSER & WAIVED
    actionable = [
        f
        for f in findings
        if f.get("severity") in ("P0", "P1")
        and f.get("status") in ("OPEN", "CONFIRMED_DEFECT")
    ]

    white_label = plan_tier.upper() in ("FORWARDER", "ENTERPRISE")
    lines: list[str] = []

    if lang == "en":
        lines.append(f"Subject: Document Amendment Request - {shipment_ref}")
        lines.append("")
        lines.append("Dear Team,")
        lines.append("Please review and revise the following discrepancies before B/L release / bank presentation:")
    elif lang == "zh":
        lines.append(f"主题：外贸单证勘误修改清单 - {shipment_ref}")
        lines.append("")
        lines.append("您好，")
        lines.append("提单确认与交单前发现以下单证不符点，请协助核对并修正：")
    else:
        lines.append(f"Subject / 主题: Document Amendment Request / 单证勘误修改清单 - {shipment_ref}")
        lines.append("")
        lines.append("Please review and revise the following items / 请协助核对并修改以下不符点：")

    lines.append("")
    if not actionable:
        if lang == "en":
            lines.append("No open document defects requiring amendment.")
        elif lang == "zh":
            lines.append("当前无需要发出勘误修改的原件不符点。")
        else:
            lines.append("No open document defects. / 当前无待发勘误的原件不符点。")
    else:
        for idx, f in enumerate(actionable, start=1):
            rid = str(f.get("rule_id", ""))
            sev = str(f.get("severity", "P0"))
            en_lbl, zh_lbl = RULE_LABELS.get(rid, (rid, rid))
            detail = f.get("detail_json") or {}
            summary = detail.get("summary") or detail.get("message") or str(detail)
            if lang == "en":
                lines.append(f"{idx}. [{sev} | {rid}] {en_lbl}")
                lines.append(f"   Detail: {summary}")
            elif lang == "zh":
                lines.append(f"{idx}. [{sev} | {rid}] {zh_lbl}")
                lines.append(f"   详情：{summary}")
            else:
                lines.append(f"{idx}. [{sev} | {rid}] {en_lbl} / {zh_lbl}")
                lines.append(f"   Detail / 详情: {summary}")

    if not white_label:
        lines.append("")
        lines.append("---")
        lines.append("Generated by TradeDocGuard (Deterministic Trade Document Pre-Check)")

    return {
        "shipment_ref": shipment_ref,
        "lang": lang,
        "item_count": len(actionable),
        "white_label": white_label,
        "text": "\n".join(lines),
    }
