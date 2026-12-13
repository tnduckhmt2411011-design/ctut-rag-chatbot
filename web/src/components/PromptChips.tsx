"use client";

interface TopicShortcut {
  label: string;
  prompt: string;
}

const TOPIC_SHORTCUTS: TopicShortcut[] = [
  {
    label: "Quy chế đào tạo",
    prompt: "Thang điểm chữ, điểm hệ 4 và xếp loại học lực CTUT được quy định thế nào?",
  },
  {
    label: "Học phí & Miễn giảm",
    prompt: "Mức thu học phí theo tín chỉ và đối tượng miễn giảm học phí tại CTUT?",
  },
  {
    label: "Học bổng KKHT",
    prompt: "Điều kiện và mức xét học bổng khuyến khích học tập theo QĐ 447/2025 là gì?",
  },
  {
    label: "Thủ tục học vụ",
    prompt: "Thủ tục xin bảo lưu kết quả học tập hoặc rút học phần cần hồ sơ gì?",
  },
];

export interface PromptChipsProps {
  onPick: (prompt: string) => void;
}

/** Suggested topic pills shown below the composer when the chat thread is empty. */
export function PromptChips({ onPick }: PromptChipsProps) {
  return (
    <div className="prompt-chips" role="group" aria-label="Gợi ý chủ đề">
      {TOPIC_SHORTCUTS.map((topic) => (
        <button
          key={topic.label}
          type="button"
          className="prompt-chip"
          onClick={() => onPick(topic.prompt)}
        >
          {topic.label}
        </button>
      ))}
    </div>
  );
}
