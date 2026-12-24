/**
 * Types for the Orvian AI Operations Analyst Chat Interface.
 * Mirrors backend Pydantic schemas in backend/app/schemas/chat.py.
 */

export interface ToolCallTrace {
  name: string
  ok: boolean
  arguments?: Record<string, unknown> | null
  result?: Record<string, unknown> | null
  error_code?: string | null
}

export interface DocumentCitation {
  citation_id: string
  doc_key: string
  document_title: string
  category: string
  version: string
  effective_date: string
  section_title: string
  page_number: number
  similarity_score: number
  excerpt: string
}

export interface ChatUsage {
  /** Provider that answered after any fallback: anthropic | gemini | groq | openai. */
  provider?: string | null
  model: string
  input_tokens: number
  output_tokens: number
  embedding_tokens?: number
  latency_ms?: number
  /** Paid-plan list-price estimate, even when a free tier answered; null if unknown. */
  estimated_cost_usd?: number | null
}

export type ChatResponseStatus =
  'ok' | 'no_data' | 'limit_reached' | 'ungrounded'

export interface ChatResponse {
  answer: string
  status: ChatResponseStatus
  as_of: string
  tool_calls: ToolCallTrace[]
  citations?: DocumentCitation[]
  usage?: ChatUsage | null
  correlation_id: string
  /** Where this exchange was saved; absent when it was not. */
  conversation_id?: string | null
}

export interface ChatHistoryTurn {
  role: 'user' | 'assistant'
  content: string
}

export interface ChatRequest {
  message: string
  /** Earlier turns, oldest first, so follow-up questions have context. */
  history?: ChatHistoryTurn[]
  /** The saved conversation to continue. */
  conversation_id?: string
}

/** One Server-Sent Event from POST /api/v1/chat/stream. */
export type ChatStreamEvent =
  | { type: 'step'; tool: string }
  | { type: 'delta'; text: string }
  | { type: 'reset' }
  | { type: 'final'; response: ChatResponse }
  | { type: 'error'; code: string; message: string; correlation_id?: string }

export interface ChatErrorDetail {
  code: string
  message: string
  correlation_id?: string
}

export interface ChatMessageItem {
  id: string
  role: 'user' | 'assistant'
  content: string
  status?: ChatResponseStatus | 'error' | 'stopped'
  as_of?: string
  tool_calls?: ToolCallTrace[]
  citations?: DocumentCitation[]
  usage?: ChatUsage | null
  correlation_id?: string
  timestamp: string
  error?: string
}
