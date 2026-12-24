import type { Page, Route } from '@playwright/test'

export const demoUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'demo@orvian.test',
  full_name: 'Demo Visitor',
  is_active: true,
  is_verified: true,
  role: 'demo',
  auth_provider: 'demo',
  created_at: '2026-10-01T00:00:00Z',
}

/** Someone who has just signed up and has no company yet. */
export const newMember = {
  ...demoUser,
  id: '00000000-0000-0000-0000-000000000002',
  email: 'owner@orvian.test',
  full_name: 'New Owner',
  role: 'user',
  auth_provider: 'local',
}

const savedChats = [
  {
    id: 'c-e2e',
    title: 'Which customers pay late?',
    created_at: '2026-12-08T09:00:00Z',
    updated_at: '2026-12-08T09:01:00Z',
  },
]

const savedChat = {
  ...savedChats[0],
  messages: [
    {
      id: 'm1',
      role: 'user',
      content: 'Which customers pay late?',
      response: null,
      created_at: '2026-12-08T09:00:00Z',
    },
    {
      id: 'm2',
      role: 'assistant',
      content: '**Kestrel Analytics** pays late.',
      response: {
        answer: '**Kestrel Analytics** pays late.',
        status: 'ok',
        as_of: '2026-12-08',
        tool_calls: [],
        citations: [],
        correlation_id: 'req-e2e-saved',
      },
      created_at: '2026-12-08T09:01:00Z',
    },
  ],
}

const documents = {
  documents: [
    {
      doc_key: 'DOC-REFUNDS',
      title: 'Refund and Credit Policy',
      category: 'refunds',
      version: 'v2.0',
      effective_date: '2026-01-15',
      filename: 'refunds.md',
      sections: 5,
    },
  ],
  can_edit: false,
  shown_in_public_demo: true,
}

export type StreamEvent = Record<string, unknown>

export interface MockApi {
  /** Bodies sent to /chat/stream, in order. */
  chatRequests: Record<string, unknown>[]
}

const json = (route: Route, status: number, body: unknown) =>
  route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })

/**
 * Serve the API the app calls: health, auth (signed out until "Try the demo") and the chat
 * stream, which answers each question with the next scripted list of SSE events.
 */
export async function mockApi(
  page: Page,
  answers: StreamEvent[][],
  signedInAs?: typeof demoUser,
): Promise<MockApi> {
  const api: MockApi = { chatRequests: [] }
  let user = signedInAs
  let company: Record<string, unknown> | null = null
  const queue = [...answers]

  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/v1', '')
    if (path === '/health') return json(route, 200, { status: 'ok' })
    if (path === '/auth/me') {
      return user
        ? json(route, 200, user)
        : json(route, 401, { detail: 'Not authenticated' })
    }
    if (path === '/auth/demo-login') {
      user = demoUser
      return json(route, 200, { message: 'Signed in', user: demoUser })
    }
    if (path === '/chat/stream') {
      api.chatRequests.push(
        route.request().postDataJSON() as Record<string, unknown>,
      )
      const events = queue.shift() ?? []
      return route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(''),
      })
    }
    if (path === '/company') {
      if (route.request().method() === 'GET') {
        return json(route, 200, { company, currencies: ['EUR', 'USD'] })
      }
      const details = route.request().postDataJSON() as Record<string, unknown>
      company = {
        ...details,
        is_demo: false,
        can_manage: true,
        customers: 0,
        invoices: 0,
        payments: 0,
      }
      return json(route, 201, company)
    }
    if (path === '/company/import') {
      const body = route.request().postData() ?? ''
      const saved = /name="save"\s+true/.test(body)
      if (saved) company = { ...company, customers: 1 }
      const none = { new: 0, updated: 0, unchanged: 0 }
      return json(route, 200, {
        saved,
        counts: {
          customers: { ...none, new: 1 },
          invoices: none,
          payments: none,
        },
        issues: [],
        issue_count: 0,
        notices: [],
      })
    }
    if (path === '/company/delete') {
      company = null
      // As the real API does: no body, but still labelled as JSON.
      return route.fulfill({ status: 204, contentType: 'application/json' })
    }
    if (path === '/conversations') return json(route, 200, savedChats)
    if (path === '/conversations/c-e2e') return json(route, 200, savedChat)
    if (path === '/documents') return json(route, 200, documents)
    return json(route, 404, { detail: `Not mocked: ${path}` })
  })
  return api
}
