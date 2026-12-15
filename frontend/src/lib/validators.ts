import type { PdfNormRect } from "./types";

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

export function parsePageRange(
  rangeStr: string,
  totalPages: number
): { valid: boolean; pages: number[]; error?: string } {
  const s = rangeStr.trim();
  if (!s) return { valid: true, pages: Array.from({ length: Math.max(totalPages, 1) }, (_, i) => i + 1) };
  const pages = new Set<number>();
  for (const token of s.split(",")) {
    const part = token.trim();
    if (!part) return { valid: false, pages: [], error: "Empty segment in page range" };
    const m = /^(\d+)(?:-(\d+))?$/.exec(part);
    if (!m) return { valid: false, pages: [], error: `Invalid page range '${part}'` };
    const start = Number(m[1]);
    const end = m[2] ? Number(m[2]) : start;
    if (start < 1 || end < start || end > totalPages) {
      return { valid: false, pages: [], error: `Range ${part} out of bounds (1-${totalPages})` };
    }
    for (let p = start; p <= end; p++) pages.add(p);
  }
  return { valid: true, pages: Array.from(pages).sort((a, b) => a - b) };
}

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
