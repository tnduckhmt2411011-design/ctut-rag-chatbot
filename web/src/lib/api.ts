import type {
  CourseCategory,
  FeedbackRequestPayload,
  FeedbackResponsePayload,
  GpaResult,
  ScholarshipResult,
  SourceItem,
} from "./types";

export const COLD_START_NETWORK_ERROR =
  "Không thể kết nối máy chủ (hệ thống có thể đang khởi động lại, vui lòng thử lại sau 15–30 giây).";

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  return configured.replace(/\/+$/, "");
}

export function getBetaSurveyUrl(): string | null {
  const raw = process.env.NEXT_PUBLIC_BETA_SURVEY_URL;
  if (!raw) {
    return null;
  }
  const trimmed = raw.trim();
  return isSafeHttpUrl(trimmed) ? trimmed : null;
}

export async function safeFetch(input: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch (err) {
    if (
      init?.signal?.aborted ||
      (err instanceof Error && err.name === "AbortError") ||
      (typeof DOMException !== "undefined" &&
        err instanceof DOMException &&
        err.name === "AbortError")
    ) {
      throw err;
    }
    throw new Error(COLD_START_NETWORK_ERROR);
  }
}

export function isSafeHttpUrl(rawUrl: string | null | undefined): rawUrl is string {
  if (!rawUrl) {
    return false;
  }
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

async function extractErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as {
      detail?: string | Array<{ msg?: string }>;
    };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const msgs = body.detail
        .map((item) => (typeof item?.msg === "string" ? item.msg.trim() : ""))
        .filter(Boolean);
      if (msgs.length > 0) {
        return msgs.join("; ");
      }
    }
  } catch {
    // Keep generic fallback message if response is not JSON.
  }
  return fallback;
}

export interface StreamChatCallbacks {
  onToken: (token: string) => void;
  onSources: (sources: SourceItem[]) => void;
  onDone: (meta: { session_id: string; message_id: string; refused: boolean }) => void;
}

export interface StreamChatRequest {
  question: string;
  session_id: string | null;
  cohort: number | null;
  consent: boolean;
}

function dispatchSseFrame(rawFrame: string, callbacks: StreamChatCallbacks): void {
  const trimmed = rawFrame.trim();
  if (!trimmed) {
    return;
  }
  let eventName = "message";
  const dataLines: string[] = [];
  for (const line of trimmed.split("\n")) {
    if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trim());
    }
  }
  if (dataLines.length === 0) {
    return;
  }
  const payload = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
  if (eventName === "token") {
    if (typeof payload.text === "string") {
      callbacks.onToken(payload.text);
    }
  } else if (eventName === "sources") {
    const items = Array.isArray(payload.sources) ? (payload.sources as SourceItem[]) : [];
    callbacks.onSources(items);
  } else if (eventName === "done") {
    callbacks.onDone({
      session_id: String(payload.session_id ?? ""),
      message_id: String(payload.message_id ?? ""),
      refused: Boolean(payload.refused),
    });
  } else if (eventName === "error") {
    const detail =
      typeof payload.detail === "string" && payload.detail.trim()
        ? payload.detail
        : "Hệ thống đang quá tải, vui lòng thử lại sau.";
    throw new Error(detail);
  }
}

export async function streamChat(
  request: StreamChatRequest,
  callbacks: StreamChatCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const response = await safeFetch(`${getApiBaseUrl()}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok) {
    const msg = await extractErrorDetail(
      response,
      "Không thể kết nối máy chủ trả lời câu hỏi. Vui lòng thử lại sau.",
    );
    throw new Error(msg);
  }
  if (!response.body) {
    throw new Error("Trình duyệt không hỗ trợ đọc luồng phản hồi.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      dispatchSseFrame(frame, callbacks);
    }
  }
  const trailing = (buffer + decoder.decode()).replace(/\r\n/g, "\n");
  if (trailing.trim()) {
    for (const frame of trailing.split("\n\n")) {
      dispatchSseFrame(frame, callbacks);
    }
  }
}

export async function submitFeedback(
  payload: FeedbackRequestPayload,
): Promise<FeedbackResponsePayload> {
  const response = await safeFetch(`${getApiBaseUrl()}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await extractErrorDetail(response, "Không thể gửi phản hồi lúc này."));
  }
  return (await response.json()) as FeedbackResponsePayload;
}

export interface ToolCoursePayload {
  name: string;
  credits: number;
  score10: number;
  category: CourseCategory;
  attempt: number;
}

export async function computeGpaTool(courses: ToolCoursePayload[]): Promise<GpaResult> {
  const response = await safeFetch(`${getApiBaseUrl()}/tools/gpa`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ courses }),
  });
  if (!response.ok) {
    throw new Error(await extractErrorDetail(response, "Dữ liệu học phần chưa hợp lệ."));
  }
  return (await response.json()) as GpaResult;
}

export interface ScholarshipToolPayload {
  courses: ToolCoursePayload[];
  conduct_score: number;
  semester_credits: number;
  has_disciplinary_action: boolean;
}

export async function checkScholarshipTool(
  payload: ScholarshipToolPayload,
): Promise<ScholarshipResult> {
  const response = await safeFetch(`${getApiBaseUrl()}/tools/scholarship`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await extractErrorDetail(response, "Không thể kiểm tra điều kiện học bổng."));
  }
  return (await response.json()) as ScholarshipResult;
}
