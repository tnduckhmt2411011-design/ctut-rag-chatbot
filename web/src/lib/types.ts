export type CourseCategory = "normal" | "gdtc" | "gdqp_an" | "condition" | "pass_only" | "exempt";

export interface SourceItem {
  doc_id: string;
  title: string;
  article: string | null;
  page: number | null;
  source_url: string | null;
  snippet: string;
  cited: boolean;
  issued_date?: string | null;
  doc_type?: string | null;
  doc_tier?: "primary" | "handbook" | "report" | null;
  freshness?: "current" | "handbook" | "reference" | "aging" | null;
  superseded_by?: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: SourceItem[];
  refused?: boolean;
  streaming?: boolean;
  stopped?: boolean;
  error?: string | null;
  backendMessageId?: string | null;
  feedbackStatus?: string | null;
  feedbackRating?: "up" | "down" | null;
}

export interface CourseInputRow {
  id: string;
  name: string;
  credits: string;
  score10: string;
  category: CourseCategory;
  attempt: string;
}

export interface GpaBreakdownItem {
  name: string;
  credits: number;
  rounded_score10?: number;
  letter: string | null;
  point4: number | null;
  counted: boolean;
  reason?: string | null;
}

export interface GpaResult {
  gpa4: number;
  total_credits: number;
  classification: string;
  breakdown: GpaBreakdownItem[];
}

export interface ScholarshipResult {
  eligible: boolean;
  tier: string | null;
  reasons: string[];
}

export interface FeedbackRequestPayload {
  message_id: string;
  rating: "up" | "down";
  comment: string | null;
  consent: boolean;
}

export interface FeedbackResponsePayload {
  recorded: boolean;
  message_id: string;
}
