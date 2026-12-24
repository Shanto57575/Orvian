/** Mirrors backend/app/schemas/conversations.py. */
import type { ChatResponse } from './chat'

export interface ConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface SavedMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  /** The answer as it was given, with its sources; null for questions. */
  response?: ChatResponse | null
  created_at: string
}

export interface ConversationDetail extends ConversationSummary {
  messages: SavedMessage[]
}
