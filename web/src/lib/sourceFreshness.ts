import type { SourceItem } from "./types";

export type SourceFreshnessTone = "pass" | "info" | "neutral" | "warn";

export interface SourceFreshnessMeta {
  chipLabel: string;
  drawerLabel: string;
  tone: SourceFreshnessTone;
  formattedDate: string | null;
  supersededNotice: string | null;
}

const SUPERSEDED_NOTICE =
  "Tài liệu tham khảo cũ — nhà trường đã ban hành văn bản cập nhật mới hơn.";

interface ParsedIsoDate {
  year: string;
  month: string;
  day: string;
}

function parseIsoDate(isoDate?: string | null): ParsedIsoDate | null {
  if (typeof isoDate !== "string") {
    return null;
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim());
  if (!match) {
    return null;
  }
  const [, year, month, day] = match;
  const yearNum = Number(year);
  const monthNum = Number(month);
  const dayNum = Number(day);
  if (monthNum < 1 || monthNum > 12 || dayNum < 1 || dayNum > 31) {
    return null;
  }
  const candidate = new Date(Date.UTC(yearNum, monthNum - 1, dayNum));
  if (
    candidate.getUTCFullYear() !== yearNum ||
    candidate.getUTCMonth() !== monthNum - 1 ||
    candidate.getUTCDate() !== dayNum
  ) {
    return null;
  }
  return { year, month, day };
}

/** Extracts the 4-digit year from a valid calendar `YYYY-MM-DD` string. */
export function extractYear(isoDate?: string | null): string | null {
  return parseIsoDate(isoDate)?.year ?? null;
}

/** Formats a valid calendar `YYYY-MM-DD` string as `DD/MM/YYYY`. */
export function formatIssuedDateVi(isoDate?: string | null): string | null {
  const parsed = parseIsoDate(isoDate);
  if (!parsed) {
    return null;
  }
  return `${parsed.day}/${parsed.month}/${parsed.year}`;
}

/** Maps source freshness metadata into chip/drawer labels, tone, date, and notice. */
export function getSourceFreshnessMeta(src: SourceItem): SourceFreshnessMeta | null {
  const parsedDate = parseIsoDate(src.issued_date);
  const year = parsedDate?.year ?? null;
  const formattedDate = parsedDate ? `${parsedDate.day}/${parsedDate.month}/${parsedDate.year}` : null;
  const isSuperseded =
    typeof src.superseded_by === "string" && src.superseded_by.trim().length > 0;

  switch (src.freshness) {
    case "current":
      return {
        chipLabel: year ? `Hiện hành ${year}` : "Hiện hành",
        drawerLabel: year ? `Hiện hành (${year})` : "Hiện hành",
        tone: "pass",
        formattedDate,
        supersededNotice: null,
      };
    case "handbook":
      return {
        chipLabel: year ? `Sổ tay ${year}` : "Sổ tay",
        drawerLabel: year ? `Sổ tay sinh viên (${year})` : "Sổ tay sinh viên",
        tone: "info",
        formattedDate,
        supersededNotice: null,
      };
    case "reference":
      return {
        chipLabel: year ? `Báo cáo ${year}` : "Báo cáo",
        drawerLabel: year ? `Báo cáo tham khảo (${year})` : "Báo cáo tham khảo",
        tone: "neutral",
        formattedDate,
        supersededNotice: null,
      };
    case "aging":
      if (isSuperseded) {
        return {
          chipLabel: year ? `Bản cũ ${year}` : "Bản cũ",
          drawerLabel: year ? `Tham khảo cũ (${year})` : "Tham khảo cũ",
          tone: "warn",
          formattedDate,
          supersededNotice: SUPERSEDED_NOTICE,
        };
      }
      return {
        chipLabel: year ? `Cũ ${year}` : "Cũ",
        drawerLabel: year ? `Văn bản cũ (${year})` : "Văn bản cũ",
        tone: "warn",
        formattedDate,
        supersededNotice: null,
      };
    default:
      return null;
  }
}
