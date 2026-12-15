"""TradeDocGuard deterministic trade compliance domain package."""

from trade_domain.amendment import generate_amendment_notice
from trade_domain.mapper import apply_parser_overrides, map_parsed_document
from trade_domain.pdf_export import DRAFT_WATERMARK_TEXT, render_draft_pdf, safe_url_fetcher
from trade_domain.rules import evaluate_rules, validate_config, validate_finding_resolution
from trade_domain.schemas import (
    DomainValidationError,
    FindingGroup,
    LineItem,
    MasterPartyBaseline,
    RuleEngineConfig,
    RuleEngineOutput,
    RuleFindingRecord,
    SecurityBlockedURLError,
    TradeDocumentPayload,
)

__all__ = [
    "DRAFT_WATERMARK_TEXT",
    "DomainValidationError",
    "FindingGroup",
    "LineItem",
    "MasterPartyBaseline",
    "RuleEngineConfig",
    "RuleEngineOutput",
    "RuleFindingRecord",
    "SecurityBlockedURLError",
    "TradeDocumentPayload",
    "apply_parser_overrides",
    "evaluate_rules",
    "generate_amendment_notice",
    "map_parsed_document",
    "render_draft_pdf",
    "safe_url_fetcher",
    "validate_config",
    "validate_finding_resolution",
]
