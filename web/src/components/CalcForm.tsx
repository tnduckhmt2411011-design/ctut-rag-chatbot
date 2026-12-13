"use client";

import { useRef, useState } from "react";

import {
  CheckCircleIcon,
  PlusIcon,
  ShieldCheckIcon,
  TrashIcon,
  XCircleIcon,
} from "@/components/Icons";
import { checkScholarshipTool, computeGpaTool, type ToolCoursePayload } from "@/lib/api";
import type { CourseCategory, CourseInputRow, GpaResult, ScholarshipResult } from "@/lib/types";

type QrefTone = "high" | "good" | "mid" | "warn" | "fail";

interface GradeBandItem {
  min: string;
  letter: string;
  point4: string;
  tone: QrefTone;
  barPct: number;
}

const CTUT_GRADE_BANDS: GradeBandItem[] = [
  { min: "≥ 9.5", letter: "A+", point4: "4.0", tone: "high", barPct: 100 },
  { min: "8.5–9.4", letter: "A", point4: "3.8", tone: "high", barPct: 95 },
  { min: "8.0–8.4", letter: "B+", point4: "3.5", tone: "good", barPct: 87.5 },
  { min: "7.0–7.9", letter: "B", point4: "3.0", tone: "good", barPct: 75 },
  { min: "6.5–6.9", letter: "C+", point4: "2.5", tone: "mid", barPct: 62.5 },
  { min: "5.5–6.4", letter: "C", point4: "2.0", tone: "mid", barPct: 50 },
  { min: "5.0–5.4", letter: "D+", point4: "1.5", tone: "warn", barPct: 37.5 },
  { min: "4.0–4.9", letter: "D", point4: "1.0", tone: "warn", barPct: 25 },
  { min: "< 4.0", letter: "F", point4: "0.0", tone: "fail", barPct: 6 },
];

const SCHOLARSHIP_GATES = [
  { value: "≥ 12 TC", label: "Học kỳ chính" },
  { value: "≥ 5.0 / 1.5", label: "Thi lần 1" },
  { value: "Không", label: "Kỷ luật" },
];

const SCHOLARSHIP_TIERS: Array<{
  tier: string;
  gpa: string;
  drl: string;
  tone: QrefTone;
}> = [
  { tier: "Xuất sắc", gpa: "≥ 3.60", drl: "≥ 90", tone: "high" },
  { tier: "Giỏi", gpa: "≥ 3.20", drl: "≥ 80", tone: "good" },
  { tier: "Khá", gpa: "≥ 2.50", drl: "≥ 65", tone: "mid" },
];

function makeCourseRow(seed: number): CourseInputRow {
  return {
    id: `row-${seed}`,
    name: "",
    credits: "3",
    score10: "",
    category: "normal",
    attempt: "1",
  };
}

function QuickReferenceContent() {
  return (
    <div className="qref-root">
      <div className="qref-section">
        <div className="qref-section-head">
          <span className="qref-section-title">Thang điểm quy đổi</span>
          <span className="qref-section-doc">QĐ 336/2025 · 400/2021</span>
        </div>
        <div className="qref-grade-list">
          {CTUT_GRADE_BANDS.map((band) => (
            <div key={band.letter} className="qref-grade-row">
              <span className={`qref-letter qref-tone-${band.tone}`}>{band.letter}</span>
              <span className="qref-range">{band.min}</span>
              <span className="qref-bar-track" aria-hidden="true">
                <span
                  className={`qref-bar-fill qref-tone-${band.tone}`}
                  style={{ width: `${band.barPct}%` }}
                />
              </span>
              <span className="qref-point">{band.point4}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="qref-section qref-section-divided">
        <div className="qref-section-head">
          <span className="qref-section-title">Học bổng KKHT</span>
          <span className="qref-section-doc">QĐ 447/2025 · 342/2025</span>
        </div>
        <div className="qref-gates">
          {SCHOLARSHIP_GATES.map((gate) => (
            <div key={gate.label} className="qref-gate">
              <span className="qref-gate-value">{gate.value}</span>
              <span className="qref-gate-label">{gate.label}</span>
            </div>
          ))}
        </div>
        <div className="qref-tiers">
          {SCHOLARSHIP_TIERS.map((item) => (
            <div key={item.tier} className="qref-tier-row">
              <span className={`qref-tier-badge qref-tone-${item.tone}`}>{item.tier}</span>
              <span className="qref-tier-metric">GPA {item.gpa}</span>
              <span className="qref-tier-metric">ĐRL {item.drl}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function CalcForm() {
  const nextRowIdRef = useRef(2);
  const [rows, setRows] = useState<CourseInputRow[]>(() => [makeCourseRow(1)]);
  const [conductScore, setConductScore] = useState("85");
  const [semesterCredits, setSemesterCredits] = useState("15");
  const [hasDiscipline, setHasDiscipline] = useState(false);

  const [gpaResult, setGpaResult] = useState<GpaResult | null>(null);
  const [scholarshipResult, setScholarshipResult] = useState<ScholarshipResult | null>(null);
  const [refExpanded, setRefExpanded] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loadingMode, setLoadingMode] = useState<"gpa" | "scholarship" | null>(null);

  const updateRow = (id: string, patch: Partial<CourseInputRow>) => {
    setRows((prev) => prev.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  };

  const addRow = () => {
    const nextId = nextRowIdRef.current;
    nextRowIdRef.current += 1;
    setRows((prev) => [...prev, makeCourseRow(nextId)]);
  };

  const removeRow = (id: string) => {
    setRows((prev) => (prev.length > 1 ? prev.filter((row) => row.id !== id) : prev));
  };

  const buildPayloadCourses = (): ToolCoursePayload[] | null => {
    const parsed: ToolCoursePayload[] = [];
    for (let idx = 0; idx < rows.length; idx += 1) {
      const row = rows[idx];
      const name = row.name.trim() || `Học phần ${idx + 1}`;
      const credits = Number.parseInt(row.credits, 10);
      const score10 = Number.parseFloat(row.score10.replace(",", "."));
      const attempt = Number.parseInt(row.attempt, 10);

      if (!Number.isInteger(credits) || credits < 1) {
        setErrorMsg(`Học phần ${idx + 1}: Số tín chỉ phải là số nguyên >= 1.`);
        return null;
      }
      if (!Number.isFinite(score10) || score10 < 0 || score10 > 10) {
        setErrorMsg(`Học phần ${idx + 1}: Điểm hệ 10 phải nằm trong [0.0, 10.0].`);
        return null;
      }
      if (!Number.isInteger(attempt) || attempt < 1) {
        setErrorMsg(`Học phần ${idx + 1}: Lần học phải là số nguyên >= 1.`);
        return null;
      }
      parsed.push({
        name,
        credits,
        score10,
        category: row.category,
        attempt,
      });
    }
    return parsed;
  };

  const handleComputeGpa = async () => {
    setErrorMsg(null);
    const courses = buildPayloadCourses();
    if (!courses) {
      return;
    }
    setLoadingMode("gpa");
    try {
      const res = await computeGpaTool(courses);
      setGpaResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể tính GPA.");
    } finally {
      setLoadingMode(null);
    }
  };

  const handleCheckScholarship = async () => {
    setErrorMsg(null);
    const courses = buildPayloadCourses();
    if (!courses) {
      return;
    }
    const conduct = Number.parseInt(conductScore, 10);
    const semCredits = Number.parseInt(semesterCredits, 10);
    if (!Number.isInteger(conduct) || conduct < 0 || conduct > 100) {
      setErrorMsg("Điểm rèn luyện phải là số nguyên trong [0, 100].");
      return;
    }
    if (!Number.isInteger(semCredits) || semCredits < 0) {
      setErrorMsg("Số tín chỉ đăng ký học kỳ phải >= 0.");
      return;
    }

    setLoadingMode("scholarship");
    try {
      const schRes = await checkScholarshipTool({
        courses,
        conduct_score: conduct,
        semester_credits: semCredits,
        has_disciplinary_action: hasDiscipline,
      });
      setScholarshipResult(schRes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể kiểm tra học bổng.");
    } finally {
      setLoadingMode(null);
    }
  };

  const hasResults = gpaResult !== null || scholarshipResult !== null;
  const meterPct = gpaResult ? Math.max(0, Math.min(100, (gpaResult.gpa4 / 4) * 100)) : 0;

  return (
    <section className="calc-scroll-region">
      <div className="notice-box notice-info">
        <ShieldCheckIcon size={18} className="notice-icon" />
        <div className="notice-body">
          <p>Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại.</p>
          <p className="notice-subtext">
            Tính toán tất định cho hệ đại học chính quy CTUT theo QĐ 336/2025, QĐ 400/2021 &amp; điều
            kiện học bổng QĐ 447/2025, QĐ 342/2025 (không gọi LLM).
          </p>
        </div>
      </div>

      <div className="calc-workbench">
        <div className="calc-left-col">
          <div className="calc-section">
            <div className="section-header-row">
              <h2>Danh sách học phần</h2>
              <button type="button" className="btn-secondary" onClick={addRow}>
                <PlusIcon size={16} />
                <span>Thêm học phần</span>
              </button>
            </div>

            <div className="course-list">
              {rows.map((row, idx) => (
                <div key={row.id} className="course-row-card">
                  <div className="course-head-row">
                    <div className="course-field">
                      <label htmlFor={`course-name-${row.id}`} className="field-label">
                        Tên học phần {idx + 1}
                      </label>
                      <input
                        id={`course-name-${row.id}`}
                        type="text"
                        className="text-input"
                        placeholder="Ví dụ: Giải tích 1"
                        value={row.name}
                        onChange={(e) => updateRow(row.id, { name: e.target.value })}
                      />
                    </div>

                    {rows.length > 1 && (
                      <button
                        type="button"
                        className="btn-danger-outline"
                        onClick={() => removeRow(row.id)}
                        aria-label={`Xóa học phần ${idx + 1}`}
                      >
                        <TrashIcon size={15} />
                        <span>Xóa</span>
                      </button>
                    )}
                  </div>

                  <div className="course-fields-row">
                    <div className="course-field">
                      <label htmlFor={`course-credits-${row.id}`} className="field-label">
                        Số tín chỉ {idx + 1}
                      </label>
                      <input
                        id={`course-credits-${row.id}`}
                        type="number"
                        min={1}
                        className="text-input"
                        value={row.credits}
                        onChange={(e) => updateRow(row.id, { credits: e.target.value })}
                      />
                    </div>

                    <div className="course-field">
                      <label htmlFor={`course-score-${row.id}`} className="field-label">
                        Điểm hệ 10 {idx + 1}
                      </label>
                      <input
                        id={`course-score-${row.id}`}
                        type="number"
                        min={0}
                        max={10}
                        step="0.1"
                        className="text-input"
                        placeholder="0.0–10.0"
                        value={row.score10}
                        onChange={(e) => updateRow(row.id, { score10: e.target.value })}
                      />
                    </div>

                    <div className="course-field">
                      <label htmlFor={`course-category-${row.id}`} className="field-label">
                        Loại học phần {idx + 1}
                      </label>
                      <select
                        id={`course-category-${row.id}`}
                        className="select-input"
                        value={row.category}
                        onChange={(e) =>
                          updateRow(row.id, { category: e.target.value as CourseCategory })
                        }
                      >
                        <option value="normal">Bình thường</option>
                        <option value="gdtc">Giáo dục thể chất</option>
                        <option value="gdqp_an">GDQP - An ninh</option>
                        <option value="condition">Học phần điều kiện</option>
                        <option value="pass_only">Chỉ đạt (P)</option>
                        <option value="exempt">Miễn công nhận (R)</option>
                      </select>
                    </div>

                    <div className="course-field">
                      <label htmlFor={`course-attempt-${row.id}`} className="field-label">
                        Lần học {idx + 1}
                      </label>
                      <input
                        id={`course-attempt-${row.id}`}
                        type="number"
                        min={1}
                        className="text-input"
                        value={row.attempt}
                        onChange={(e) => updateRow(row.id, { attempt: e.target.value })}
                      />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="scholarship-params">
            <h2>Thông số xét học bổng KKHT (tùy chọn)</h2>
            <div className="param-grid">
              <div className="course-field">
                <label htmlFor="conduct-score" className="field-label">
                  Điểm rèn luyện (0–100)
                </label>
                <input
                  id="conduct-score"
                  type="number"
                  min={0}
                  max={100}
                  className="text-input"
                  value={conductScore}
                  onChange={(e) => setConductScore(e.target.value)}
                />
              </div>

              <div className="course-field">
                <label htmlFor="semester-credits" className="field-label">
                  Số tín chỉ đăng ký học kỳ
                </label>
                <input
                  id="semester-credits"
                  type="number"
                  min={0}
                  className="text-input"
                  value={semesterCredits}
                  onChange={(e) => setSemesterCredits(e.target.value)}
                />
              </div>

              <label className="consent-toggle discipline-check">
                <input
                  type="checkbox"
                  checked={hasDiscipline}
                  onChange={(e) => setHasDiscipline(e.target.checked)}
                />
                <span>Đang bị kỷ luật từ mức khiển trách trở lên</span>
              </label>
            </div>
          </div>

          {errorMsg && (
            <div className="error-banner" role="alert">
              {errorMsg}
            </div>
          )}

          <div className="calc-actions">
            <button
              type="button"
              className="btn-primary"
              disabled={loadingMode !== null}
              onClick={() => void handleComputeGpa()}
            >
              {loadingMode === "gpa" ? "Đang tính GPA..." : "Tính GPA"}
            </button>
            <button
              type="button"
              className="btn-teal"
              disabled={loadingMode !== null}
              onClick={() => void handleCheckScholarship()}
            >
              {loadingMode === "scholarship" ? "Đang kiểm tra..." : "Kiểm tra học bổng"}
            </button>
          </div>
        </div>

        <aside className="calc-summary-col">
          {!hasResults ? (
            <div className="quick-ref-card">
              <h2>Bảng tra nhanh quy chế CTUT</h2>
              <QuickReferenceContent />
            </div>
          ) : (
            <>
              {gpaResult && (
                <div className="result-card">
                  <h2>Kết quả GPA hệ 4</h2>
                  <div className="metric-highlight">
                    <span className="metric-big">{gpaResult.gpa4.toFixed(2)}</span>
                    <span className="metric-badge">{gpaResult.classification}</span>
                  </div>
                  <p className="muted-note">Tổng tín chỉ tính điểm: {gpaResult.total_credits}</p>

                  <div
                    className="gpa-meter"
                    role="meter"
                    aria-label="Thước mốc xếp loại GPA và học bổng"
                    aria-valuemin={0}
                    aria-valuemax={4}
                    aria-valuenow={gpaResult.gpa4}
                  >
                    <div className="gpa-meter-axis-top" aria-hidden="true">
                      <span className="gpa-tick gpa-tick-start" style={{ left: "0%" }}>
                        0
                      </span>
                      <span
                        className="gpa-tick gpa-tick-top"
                        style={{ left: "62.5%" }}
                        data-milestone="2.50"
                        title="Khá từ 2.50"
                      >
                        2.50 Khá
                      </span>
                      <span className="gpa-tick gpa-tick-end" style={{ left: "100%" }}>
                        4.00
                      </span>
                    </div>

                    <div className="gpa-meter-track">
                      <div className="gpa-meter-fill" style={{ width: `${meterPct}%` }} />
                      <span
                        className="gpa-meter-pin"
                        style={{ left: "50%" }}
                        data-pin="2.00"
                        aria-hidden="true"
                      />
                      <span
                        className="gpa-meter-pin"
                        style={{ left: "62.5%" }}
                        data-pin="2.50"
                        aria-hidden="true"
                      />
                      <span
                        className="gpa-meter-pin"
                        style={{ left: "80%" }}
                        data-pin="3.20"
                        aria-hidden="true"
                      />
                      <span
                        className="gpa-meter-pin"
                        style={{ left: "90%" }}
                        data-pin="3.60"
                        aria-hidden="true"
                      />
                      <div
                        className="gpa-meter-thumb"
                        style={{ left: `${meterPct}%` }}
                        title={`GPA ${gpaResult.gpa4.toFixed(2)} / 4.00`}
                      />
                    </div>

                    <div className="gpa-meter-axis-bottom" aria-hidden="true">
                      <span
                        className="gpa-tick gpa-tick-tier1"
                        style={{ left: "50%" }}
                        data-milestone="2.00"
                        title="Trung bình từ 2.00"
                      >
                        2.00 TB
                      </span>
                      <span
                        className="gpa-tick gpa-tick-tier1"
                        style={{ left: "90%" }}
                        data-milestone="3.60"
                        title="Xuất sắc từ 3.60"
                      >
                        3.60 XS
                      </span>
                      <span
                        className="gpa-tick gpa-tick-tier2"
                        style={{ left: "80%" }}
                        data-milestone="3.20"
                        title="Giỏi từ 3.20"
                      >
                        3.20 Giỏi
                      </span>
                    </div>
                  </div>

                  <div className="breakdown-table-wrap">
                    <table className="breakdown-table">
                      <thead>
                        <tr>
                          <th>Học phần</th>
                          <th>TC</th>
                          <th>Chữ</th>
                          <th>Hệ 4</th>
                        </tr>
                      </thead>
                      <tbody>
                        {gpaResult.breakdown.map((item, i) => (
                          <tr key={`${item.name}-${i}`}>
                            <td>{item.name}</td>
                            <td>{item.credits}</td>
                            <td>{item.letter ?? "–"}</td>
                            <td>
                              {!item.counted
                                ? item.reason === "superseded_retake"
                                  ? "Học lại (bỏ qua)"
                                  : "Loại trừ"
                                : item.point4 !== null
                                  ? item.point4.toFixed(1)
                                  : "Loại trừ"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {scholarshipResult && (
                <div className="result-card">
                  <h2>Kết quả xét học bổng KKHT</h2>
                  <div className="scholarship-status-row">
                    {scholarshipResult.eligible ? (
                      <CheckCircleIcon size={18} className="status-pass" />
                    ) : (
                      <XCircleIcon size={18} className="status-fail" />
                    )}
                    <p
                      className={scholarshipResult.eligible ? "status-pass" : "status-fail"}
                      style={{ margin: 0 }}
                    >
                      {scholarshipResult.eligible
                        ? `Đủ điều kiện — Mức ${scholarshipResult.tier ?? ""}`
                        : "Chưa đủ điều kiện xét học bổng"}
                    </p>
                  </div>
                  <ul className="reason-list">
                    {scholarshipResult.reasons.map((reason, i) => (
                      <li key={i}>{reason}</li>
                    ))}
                  </ul>
                </div>
              )}

              <details
                className="quick-ref-details"
                onToggle={(e) => setRefExpanded(e.currentTarget.open)}
              >
                <summary>Xem lại bảng quy đổi &amp; ngưỡng học bổng</summary>
                {refExpanded && (
                  <div className="quick-ref-details-body">
                    <QuickReferenceContent />
                  </div>
                )}
              </details>
            </>
          )}
        </aside>
      </div>
    </section>
  );
}
