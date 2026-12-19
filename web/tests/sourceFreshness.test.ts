import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

import type { SourceItem } from "../src/lib/types";

const require = createRequire(import.meta.url);
const {
  extractYear,
  formatIssuedDateVi,
  getSourceFreshnessMeta,
} = require("../src/lib/sourceFreshness.ts") as typeof import("../src/lib/sourceFreshness");

const SUPERSEDED_NOTICE =
  "Tài liệu tham khảo cũ — nhà trường đã ban hành văn bản cập nhật mới hơn.";

function source(extra: Omit<Partial<SourceItem>, "freshness"> & { freshness?: unknown } = {}): SourceItem {
  return {
    doc_id: "doc-1",
    title: "Quy chế mẫu",
    article: "Điều 1",
    page: 1,
    source_url: "https://ctuet.edu.vn/doc.pdf",
    snippet: "Nội dung mẫu.",
    cited: true,
    ...extra,
  } as SourceItem;
}

test("extractYear and formatIssuedDateVi accept valid ISO dates and reject invalid ones", () => {
  assert.equal(extractYear("2026-07-09"), "2026");
  assert.equal(formatIssuedDateVi("2026-07-09"), "09/07/2026");
  assert.equal(extractYear("2024-02-29"), "2024");
  assert.equal(formatIssuedDateVi("2024-02-29"), "29/02/2024");

  for (const bad of ["2025-99-99", "2025-02-31", "2025-02-31foo", "2025-02-29", "", null, undefined]) {
    assert.equal(extractYear(bad), null, `extractYear(${String(bad)})`);
    assert.equal(formatIssuedDateVi(bad), null, `formatIssuedDateVi(${String(bad)})`);
  }
});

test("getSourceFreshnessMeta maps current, handbook, and reference with and without year", () => {
  assert.deepEqual(
    getSourceFreshnessMeta(source({ freshness: "current", issued_date: "2026-07-09" })),
    {
      chipLabel: "Hiện hành 2026",
      drawerLabel: "Hiện hành (2026)",
      tone: "pass",
      formattedDate: "09/07/2026",
      supersededNotice: null,
    },
  );
  assert.deepEqual(getSourceFreshnessMeta(source({ freshness: "current", issued_date: null })), {
    chipLabel: "Hiện hành",
    drawerLabel: "Hiện hành",
    tone: "pass",
    formattedDate: null,
    supersededNotice: null,
  });

  assert.deepEqual(
    getSourceFreshnessMeta(source({ freshness: "handbook", issued_date: "2026-08-15" })),
    {
      chipLabel: "Sổ tay 2026",
      drawerLabel: "Sổ tay sinh viên (2026)",
      tone: "info",
      formattedDate: "15/08/2026",
      supersededNotice: null,
    },
  );
  assert.deepEqual(getSourceFreshnessMeta(source({ freshness: "handbook" })), {
    chipLabel: "Sổ tay",
    drawerLabel: "Sổ tay sinh viên",
    tone: "info",
    formattedDate: null,
    supersededNotice: null,
  });

  assert.deepEqual(
    getSourceFreshnessMeta(source({ freshness: "reference", issued_date: "2025-05-20" })),
    {
      chipLabel: "Báo cáo 2025",
      drawerLabel: "Báo cáo tham khảo (2025)",
      tone: "neutral",
      formattedDate: "20/05/2025",
      supersededNotice: null,
    },
  );
  assert.deepEqual(
    getSourceFreshnessMeta(source({ freshness: "reference", issued_date: "2025-99-99" })),
    {
      chipLabel: "Báo cáo",
      drawerLabel: "Báo cáo tham khảo",
      tone: "neutral",
      formattedDate: null,
      supersededNotice: null,
    },
  );
});

test("getSourceFreshnessMeta handles aging and superseded_by including whitespace-only values", () => {
  assert.deepEqual(
    getSourceFreshnessMeta(source({ freshness: "aging", issued_date: "2021-06-01" })),
    {
      chipLabel: "Cũ 2021",
      drawerLabel: "Văn bản cũ (2021)",
      tone: "warn",
      formattedDate: "01/06/2021",
      supersededNotice: null,
    },
  );
  assert.deepEqual(getSourceFreshnessMeta(source({ freshness: "aging" })), {
    chipLabel: "Cũ",
    drawerLabel: "Văn bản cũ",
    tone: "warn",
    formattedDate: null,
    supersededNotice: null,
  });

  assert.deepEqual(
    getSourceFreshnessMeta(
      source({ freshness: "aging", issued_date: "2025-03-10", superseded_by: "qd-425" }),
    ),
    {
      chipLabel: "Bản cũ 2025",
      drawerLabel: "Tham khảo cũ (2025)",
      tone: "warn",
      formattedDate: "10/03/2025",
      supersededNotice: SUPERSEDED_NOTICE,
    },
  );
  assert.deepEqual(
    getSourceFreshnessMeta(source({ freshness: "aging", superseded_by: "qd-425" })),
    {
      chipLabel: "Bản cũ",
      drawerLabel: "Tham khảo cũ",
      tone: "warn",
      formattedDate: null,
      supersededNotice: SUPERSEDED_NOTICE,
    },
  );

  assert.deepEqual(
    getSourceFreshnessMeta(
      source({ freshness: "aging", issued_date: "2021-06-01", superseded_by: "   " }),
    ),
    {
      chipLabel: "Cũ 2021",
      drawerLabel: "Văn bản cũ (2021)",
      tone: "warn",
      formattedDate: "01/06/2021",
      supersededNotice: null,
    },
  );
});

test("getSourceFreshnessMeta returns null for legacy missing or unknown freshness values", () => {
  assert.equal(getSourceFreshnessMeta(source()), null);
  assert.equal(getSourceFreshnessMeta(source({ freshness: null })), null);
  assert.equal(getSourceFreshnessMeta(source({ freshness: "expired" })), null);
});
