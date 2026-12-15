import type { PdfNormRect } from "./types";

const MAX_EFFECTIVE_PAGES = 30;

export function sanitizeRedirectPath(raw: string | null | undefined): string {
  if (!raw) return "/audits";
  const s = raw.trim();
  if (!s.startsWith("/")) return "/audits";
  if (s.length >= 2 && (s[1] === "/" || s[1] === "\\")) return "/audits";
  const low = s.toLowerCase();
  if (low.includes("://") || low.includes("javascript:") || low.includes("data:") || s.includes("\\")) {
    return "/audits";
  }
  return s;
}

export function normalizeHsCode(raw: string): { valid: boolean; cleaned: string; error?: string } {
  const cleaned = raw.trim().replace(/[.\s-]/g, "");
  if (!cleaned) return { valid: false, cleaned: "", error: "HS code is required" };
  if (!/^\d+$/.test(cleaned)) return { valid: false, cleaned, error: "HS code must contain digits only" };
  if (cleaned.length < 6 || cleaned.length > 10) {
    return { valid: false, cleaned, error: "HS code must be 6 to 10 digits" };
  }
  return { valid: true, cleaned };
}

export function hasDangerousHtml(raw: string): boolean {
  return /[<>]/.test(raw);
}

export function validateCnTaxId(raw: string): boolean {
  return /^[0-9A-HJ-NPQRTUWXY]{18}$/.test(raw.trim().toUpperCase());
}

export function validatePassword(pw: string): string | null {
  if (!pw || pw.trim().length === 0) return "Password is required";
  if (pw.length < 8) return "Password must be at least 8 characters";
  if (pw.length > 72) return "Password must be 72 characters or fewer";
  if (!/[A-Za-z]/.test(pw) || !/\d/.test(pw)) {
    return "Password must include both letters and numbers";
  }
  return null;
}

/**
 * Strictly aligned with backend `packages/doc_core/src/doc_core/slicing.py`:
 * - Rejects totalPages < 1
 * - Matches `^\s*(\d+)(?:\s*-\s*(\d+))?\s*$` per comma-separated token
 * - Rejects empty segments, invalid tokens, reversed ranges (start > end), out-of-bounds pages
 * - Rejects duplicate / overlapping pages within the range specification
 * - Rejects ranges exceeding the 30-page effective limit
 */
export function parsePageRange(
  rangeStr: string,
  totalPages: number,
  maxPages: number = MAX_EFFECTIVE_PAGES
): { valid: boolean; pages: number[]; error?: string; errorCode?: string } {
  if (!Number.isInteger(totalPages) || totalPages < 1) {
    return { valid: false, pages: [], error: "Document has no valid pages", errorCode: "OUT_OF_BOUNDS" };
  }
  const s = rangeStr.trim();
  if (!s) {
    const allPages = Array.from({ length: totalPages }, (_, i) => i + 1);
    if (allPages.length > maxPages) {
      return {
        valid: false,
        pages: [],
        error: `Selected ${allPages.length} pages exceeds the ${maxPages}-page limit`,
        errorCode: "PAGE_LIMIT_EXCEEDED",
      };
    }
    return { valid: true, pages: allPages };
  }

  const seen = new Set<number>();
  const ordered: number[] = [];

  for (const rawToken of s.split(",")) {
    const part = rawToken.trim();
    if (!part) {
      return { valid: false, pages: [], error: "Empty segment in page range", errorCode: "INVALID_FORMAT" };
    }
    const m = /^(\d+)(?:\s*-\s*(\d+))?$/.exec(part);
    if (!m) {
      return { valid: false, pages: [], error: `Invalid page range '${part}'`, errorCode: "INVALID_FORMAT" };
    }
    const start = Number(m[1]);
    const end = m[2] !== undefined ? Number(m[2]) : start;
    if (start < 1 || end < 1 || start > totalPages || end > totalPages) {
      return {
        valid: false,
        pages: [],
        error: `Range ${part} out of bounds (1-${totalPages})`,
        errorCode: "OUT_OF_BOUNDS",
      };
    }
    if (start > end) {
      return {
        valid: false,
        pages: [],
        error: `Range ${part} is reversed (start > end)`,
        errorCode: "REVERSED_RANGE",
      };
    }
    for (let p = start; p <= end; p++) {
      if (seen.has(p)) {
        return {
          valid: false,
          pages: [],
          error: `Page ${p} appears more than once in range`,
          errorCode: "OVERLAPPING_RANGES",
        };
      }
      seen.add(p);
      ordered.push(p);
    }
  }

  if (ordered.length > maxPages) {
    return {
      valid: false,
      pages: [],
      error: `Selected ${ordered.length} pages exceeds the ${maxPages}-page limit`,
      errorCode: "PAGE_LIMIT_EXCEEDED",
    };
  }

  return { valid: true, pages: ordered };
}

export const validatePageRange = parsePageRange;

export function checkRangesOverlap(ranges: number[][]): boolean {
  const seen = new Set<number>();
  for (const grp of ranges) {
    for (const p of grp) {
      if (seen.has(p)) return true;
      seen.add(p);
    }
  }
  return false;
}

/** Project normalized [0,1] PdfNormRect into exact pixel coordinates over rendered pdf.js canvas. */
export function projectPdfNormRect(
  rect: PdfNormRect,
  viewportWidth: number,
  viewportHeight: number
): { left: number; top: number; width: number; height: number } {
  const x0 = Math.max(0, Math.min(1, rect.x0));
  const y0 = Math.max(0, Math.min(1, rect.y0));
  const x1 = Math.max(x0, Math.min(1, rect.x1));
  const y1 = Math.max(y0, Math.min(1, rect.y1));
  return {
    left: Math.round(x0 * viewportWidth * 100) / 100,
    top: Math.round(y0 * viewportHeight * 100) / 100,
    width: Math.max(12, Math.round((x1 - x0) * viewportWidth * 100) / 100),
    height: Math.max(12, Math.round((y1 - y0) * viewportHeight * 100) / 100),
  };
}
