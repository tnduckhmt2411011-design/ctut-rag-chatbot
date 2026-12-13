"use client";

const COHORT_OPTIONS = [2025, 2024, 2023, 2022, 2021];

interface CohortSelectProps {
  value: number | null;
  onChange: (cohort: number | null) => void;
  disabled?: boolean;
}

export function CohortSelect({ value, onChange, disabled = false }: CohortSelectProps) {
  const ruleBadge =
    value === 2025 ? "QĐ 336/2025" : value !== null ? "QĐ 400/2021" : null;

  return (
    <div className="cohort-wrap">
      <label htmlFor="cohort-select" className="sr-only">
        Chọn khóa
      </label>
      <select
        id="cohort-select"
        className="select-input cohort-pill"
        value={value === null ? "" : String(value)}
        onChange={(e) => {
          const raw = e.target.value;
          onChange(raw ? Number.parseInt(raw, 10) : null);
        }}
        disabled={disabled}
      >
        <option value="">Tất cả khóa</option>
        {COHORT_OPTIONS.map((year) => (
          <option key={year} value={String(year)}>
            Khóa {year}
          </option>
        ))}
      </select>
      {ruleBadge && <span className="cohort-rule-badge">{ruleBadge}</span>}
    </div>
  );
}
