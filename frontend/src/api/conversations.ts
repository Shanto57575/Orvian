import { apiRequest } from './auth'
import type {
  ConversationDetail,
  ConversationSummary,
} from '../types/conversations'

const BASE = '/api/v1/conversations'

export const conversationsApi = {
  list(): Promise<ConversationSummary[]> {
    return apiRequest<ConversationSummary[]>(BASE)
  },
  get(id: string): Promise<ConversationDetail> {
    return apiRequest<ConversationDetail>(`${BASE}/${encodeURIComponent(id)}`)
  },
  remove(id: string): Promise<void> {
    return apiRequest<void>(`${BASE}/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    })
  },
}
