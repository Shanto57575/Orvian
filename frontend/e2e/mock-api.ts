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
): Promise<MockApi> {
  const api: MockApi = { chatRequests: [] }
  let signedIn = false
  const queue = [...answers]

  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/v1', '')
    if (path === '/health') return json(route, 200, { status: 'ok' })
    if (path === '/auth/me') {
      return signedIn
        ? json(route, 200, demoUser)
        : json(route, 401, { detail: 'Not authenticated' })
    }
    if (path === '/auth/demo-login') {
      signedIn = true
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
    return json(route, 404, { detail: `Not mocked: ${path}` })
  })
  return api
}
