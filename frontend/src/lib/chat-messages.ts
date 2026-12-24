import type {
  ChatHistoryTurn,
  ChatMessageItem,
  ChatResponse,
} from '../types/chat'
import type { SavedMessage } from '../types/conversations'

// Earlier exchanges sent with a question so follow-ups ("summarize that") have context.
// The server keeps only the most recent few and trims long answers further.
const HISTORY_MESSAGES = 6
const HISTORY_CHARS = 4000

export function recentHistory(messages: ChatMessageItem[]): ChatHistoryTurn[] {
  const turns: ChatHistoryTurn[] = []
  messages.forEach((msg, index) => {
    const answer = messages[index + 1]
    const answered =
      msg.role === 'user' &&
      answer?.role === 'assistant' &&
      answer.status !== 'error' &&
      answer.status !== 'stopped'
    if (!answered) return
    turns.push(
      { role: 'user', content: msg.content.slice(0, HISTORY_CHARS) },
      { role: 'assistant', content: answer.content.slice(0, HISTORY_CHARS) },
    )
  })
  return turns.slice(-HISTORY_MESSAGES)
}

export function answerMessage(
  id: string,
  response: ChatResponse,
  timestamp: string,
): ChatMessageItem {
  return {
    id,
    role: 'assistant',
    content: response.answer,
    status: response.status,
    as_of: response.as_of,
    tool_calls: response.tool_calls,
    citations: response.citations ?? [],
    usage: response.usage,
    correlation_id: response.correlation_id,
    timestamp,
  }
}

export function fromSavedMessage(
  saved: SavedMessage,
  timestamp: string,
): ChatMessageItem {
  return saved.role === 'assistant' && saved.response
    ? answerMessage(saved.id, saved.response, timestamp)
    : { id: saved.id, role: saved.role, content: saved.content, timestamp }
}
