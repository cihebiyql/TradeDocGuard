"""TradeDocGuard deterministic trade compliance domain package."""

from trade_domain.amendment import generate_amendment_notice
from trade_domain.effective import compute_effective_document, normalize_field_path, parse_field_path
from trade_domain.mapper import apply_parser_overrides, compute_document_coverage, map_parsed_document
from trade_domain.pdf_export import DRAFT_WATERMARK_TEXT, pdf_font_readiness, render_draft_pdf, safe_url_fetcher
from trade_domain.rules import evaluate_rules, validate_config, validate_finding_resolution
from trade_domain.vision_extractor import enrich_trade_payload_with_vision
from trade_domain.schemas import (
    CoverageStatus,
    DocumentCoverage,
    DomainValidationError,
    FindingGroup,
    LineItem,
    MasterPartyBaseline,
    OverallStatus,
    RuleEngineConfig,
    RuleEngineOutput,
    RuleFindingRecord,
    SecurityBlockedURLError,
    TradeDocumentPayload,
)

__all__ = [
    "CoverageStatus",
    "DRAFT_WATERMARK_TEXT",
    "DocumentCoverage",
    "DomainValidationError",
    "FindingGroup",
    "LineItem",
    "MasterPartyBaseline",
    "OverallStatus",
    "RuleEngineConfig",
    "RuleEngineOutput",
    "RuleFindingRecord",
    "SecurityBlockedURLError",
    "TradeDocumentPayload",
    "apply_parser_overrides",
    "compute_document_coverage",
    "compute_effective_document",
    "enrich_trade_payload_with_vision",
    "evaluate_rules",
    "generate_amendment_notice",
    "map_parsed_document",
    "normalize_field_path",
    "parse_field_path",
    "pdf_font_readiness",
    "render_draft_pdf",
    "safe_url_fetcher",
    "validate_config",
    "validate_finding_resolution",
]
