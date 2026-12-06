"use client";

import { useRef, useState } from "react";

import { checkScholarshipTool, computeGpaTool, type ToolCoursePayload } from "@/lib/api";
import type { CourseCategory, CourseInputRow, GpaResult, ScholarshipResult } from "@/lib/types";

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

export function CalcForm() {
  const nextRowIdRef = useRef(2);
  const [rows, setRows] = useState<CourseInputRow[]>(() => [makeCourseRow(1)]);
  const [conductScore, setConductScore] = useState("85");
  const [semesterCredits, setSemesterCredits] = useState("15");
  const [hasDiscipline, setHasDiscipline] = useState(false);

  const [gpaResult, setGpaResult] = useState<GpaResult | null>(null);
  const [scholarshipResult, setScholarshipResult] = useState<ScholarshipResult | null>(null);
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

  return (
    <section className="panel-card">
      <div className="notice-box notice-info">
        <p>Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại.</p>
        <p className="notice-subtext">
          Tính toán tất định theo thang điểm QĐ 336/2025 &amp; điều kiện học bổng QĐ 447/2025, QĐ
          342/2025 (không gọi LLM).
        </p>
      </div>

      <div className="calc-section">
        <div className="section-header-row">
          <h2>Danh sách học phần</h2>
          <button type="button" className="btn-secondary" onClick={addRow}>
            + Thêm học phần
          </button>
        </div>

        <div className="course-list">
          {rows.map((row, idx) => (
            <div key={row.id} className="course-row-card">
              <div className="course-field course-name">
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

              {rows.length > 1 && (
                <button
                  type="button"
                  className="btn-danger-outline"
                  onClick={() => removeRow(row.id)}
                  aria-label={`Xóa học phần ${idx + 1}`}
                >
                  Xóa
                </button>
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="scholarship-params">
        <h3>Thông số xét học bổng KKHT (tùy chọn)</h3>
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

      {(gpaResult || scholarshipResult) && (
        <div className="results-grid">
          {gpaResult && (
            <div className="result-card">
              <h3>Kết quả GPA hệ 4</h3>
              <div className="metric-highlight">
                <span className="metric-big">{gpaResult.gpa4.toFixed(2)}</span>
                <span className="metric-badge">{gpaResult.classification}</span>
              </div>
              <p className="muted-note">Tổng tín chỉ tính điểm: {gpaResult.total_credits}</p>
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
              <h3>Kết quả xét học bổng KKHT</h3>
              <p className={scholarshipResult.eligible ? "status-pass" : "status-fail"}>
                {scholarshipResult.eligible
                  ? `Đủ điều kiện — Mức ${scholarshipResult.tier ?? ""}`
                  : "Chưa đủ điều kiện xét học bổng"}
              </p>
              <ul className="reason-list">
                {scholarshipResult.reasons.map((reason, i) => (
                  <li key={i}>{reason}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
