import { expect, test } from '@playwright/test'
import { mockApi, type StreamEvent } from './mock-api'

const overdueAnswer: StreamEvent[] = [
  { type: 'step', tool: 'list_unpaid_invoices' },
  { type: 'step', tool: 'search_policy_documents' },
  { type: 'delta', text: 'Two invoices are **overdue**' },
  {
    type: 'final',
    response: {
      answer:
        'Two invoices are **overdue**, 463.45 USD in total. Both are in Tier 2 [DOC-COLLECTIONS#C02].\n\n' +
        '| Invoice | Outstanding |\n|---|---|\n| INV-000417 | 340.00 USD |\n| INV-000420 | 123.45 USD |',
      status: 'ok',
      as_of: '2026-12-09',
      correlation_id: 'req-e2e-1',
      tool_calls: [
        {
          name: 'list_unpaid_invoices',
          ok: true,
          arguments: { overdue_only: true },
          result: {
            as_of: '2026-12-09',
            overdue_only: true,
            min_days_overdue: 0,
            total_matching: 2,
            returned: 2,
            truncated: false,
            totals: [
              { currency: 'USD', invoice_count: 2, outstanding: '463.45' },
            ],
            aging: [
              {
                bucket: '31-60',
                currency: 'USD',
                invoice_count: 2,
                outstanding: '463.45',
              },
            ],
            invoices: [
              {
                invoice_number: 'INV-000417',
                customer_name: 'Coral Coast Hospitality',
                due_date: '2026-10-10',
                days_overdue: 60,
                currency: 'USD',
                outstanding: '340.00',
              },
              {
                invoice_number: 'INV-000420',
                customer_name: 'Kestrel Analytics',
                due_date: '2026-10-20',
                days_overdue: 50,
                currency: 'USD',
                outstanding: '123.45',
              },
            ],
          },
        },
        {
          name: 'search_policy_documents',
          ok: true,
          arguments: { query: 'collections tiers' },
          result: { has_evidence: true, returned: 1 },
        },
      ],
      citations: [
        {
          citation_id: 'DOC-COLLECTIONS#C02',
          doc_key: 'DOC-COLLECTIONS',
          document_title: 'Collections & Escalation SOP',
          category: 'collections',
          version: 'v1.5',
          effective_date: '2026-02-01',
          section_title: 'Section 2: Tier 2 (31-60 days)',
          page_number: 1,
          similarity_score: 0.9,
          excerpt:
            '[Collections & Escalation SOP — Section 2]\nInvoices **31 to 60 days** overdue get a soft credit hold.',
        },
      ],
      usage: {
        provider: 'gemini',
        model: 'gemini-3.5-flash-lite',
        input_tokens: 2400,
        output_tokens: 120,
        latency_ms: 3100,
        estimated_cost_usd: null,
      },
    },
  },
]

const followUp: StreamEvent[] = [
  {
    type: 'final',
    response: {
      answer: 'In short: two overdue invoices, 463.45 USD.',
      status: 'ok',
      as_of: '2026-12-09',
      correlation_id: 'req-e2e-2',
      tool_calls: [],
    },
  },
]

async function startDemo(page: import('@playwright/test').Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'Try the demo' }).first().click()
  await expect(page.getByLabel('Your question')).toBeEnabled()
}

test('a visitor asks a question and can check what the answer is based on', async ({
  page,
}) => {
  await mockApi(page, [overdueAnswer])
  await startDemo(page)

  await page.getByLabel('Your question').fill('Which invoices are overdue?')
  await page.getByRole('button', { name: 'Send message' }).click()

  const answer = page.getByRole('article', { name: 'Answer', exact: true })
  // Markdown is rendered: bold text and a table, not raw ** and pipes.
  await expect(answer.locator('strong').first()).toHaveText('overdue')
  await expect(answer.getByRole('table').first()).toContainText('INV-000420')
  await expect(answer).not.toContainText('DOC-COLLECTIONS#C02')
  // A normal answer has no status badge.
  await expect(answer).not.toContainText(/grounded|couldn't verify/i)

  // The citation marker opens the policy excerpt it points to.
  const source = answer.getByRole('button', { name: /Section 2: Tier 2/ })
  await expect(source).toHaveAttribute('aria-expanded', 'false')
  await answer.getByRole('button', { name: 'Show policy source 1' }).click()
  await expect(source).toHaveAttribute('aria-expanded', 'true')
  await expect(answer.getByText('31 to 60 days')).toBeVisible()

  // The data source lists the invoices behind the figures.
  await answer.getByRole('button', { name: /Overdue invoices/ }).click()
  await expect(
    answer.getByRole('cell', { name: 'Coral Coast Hospitality' }),
  ).toBeVisible()

  // Technical details stay closed until asked for; unknown cost is said plainly.
  await answer.getByText('Details').click()
  await expect(answer.getByText('Not available for this model')).toBeVisible()
  await expect(answer.getByText('req-e2e-1')).toBeVisible()
})

test('a follow-up question carries the earlier exchange', async ({ page }) => {
  const api = await mockApi(page, [overdueAnswer, followUp])
  await startDemo(page)

  const input = page.getByLabel('Your question')
  await input.fill('Which invoices are overdue?')
  await input.press('Enter')
  await expect(
    page.getByRole('article', { name: 'Answer', exact: true }),
  ).toHaveCount(1)

  await input.fill('Give me a short summary')
  await input.press('Enter')
  await expect(
    page.getByText('In short: two overdue invoices, 463.45 USD.'),
  ).toBeVisible()

  expect(api.chatRequests[0]).toEqual({
    message: 'Which invoices are overdue?',
    history: [],
  })
  expect(api.chatRequests[1]?.history).toEqual([
    { role: 'user', content: 'Which invoices are overdue?' },
    { role: 'assistant', content: expect.stringContaining('463.45 USD') },
  ])
})

test('a failed answer shows one clear error with its request ID', async ({
  page,
}) => {
  await mockApi(page, [
    [
      { type: 'step', tool: 'get_revenue_summary' },
      {
        type: 'error',
        code: 'llm_unavailable',
        message:
          'The AI provider is temporarily unavailable. Please try again shortly.',
        correlation_id: 'req-e2e-err',
      },
    ],
  ])
  await startDemo(page)

  await page.getByLabel('Your question').fill('Revenue in September?')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect(
    page.getByText('The AI provider is temporarily unavailable.', {
      exact: false,
    }),
  ).toHaveCount(1)
  await expect(page.getByText(/req-e2e-err/)).toBeVisible()
  // The question box is usable again.
  await expect(page.getByLabel('Your question')).toBeEnabled()
})
