import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/auth'
import { chatApi } from '../api/chat'
import { companyApi } from '../api/company'
import { conversationsApi } from '../api/conversations'
import { documentsApi } from '../api/documents'
import { AuthContext } from '../context/auth-context'
import { demoCompany } from '../test/fixtures'
import { fileProblem, hasDetailsBlock } from '../lib/documents'
import type { ConversationDetail } from '../types/conversations'
import type { User } from '../types/auth'
import type { DocumentList } from '../types/documents'
import { ChatCard } from './chat/ChatCard'

function renderChat(role: User['role'] = 'user') {
  const user: User = {
    id: 'u1',
    email: 'a@example.com',
    is_active: true,
    is_verified: true,
    role,
    auth_provider: 'local',
    created_at: '2026-01-01T00:00:00Z',
  }
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  vi.spyOn(companyApi, 'get').mockResolvedValue(demoCompany)
  client.setQueryData(['company', user.id], demoCompany)
  return render(
    <QueryClientProvider client={client}>
      <AuthContext
        value={{
          user,
          isAuthenticated: true,
          isVerified: true,
          isDemo: role === 'demo',
          isLoading: false,
          isAuthBusy: false,
          login: vi.fn(),
          demoLogin: vi.fn(),
          logout: vi.fn(),
          register: vi.fn(),
          verifyOtp: vi.fn(),
          refetchUser: vi.fn(),
        }}
      >
        <ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />
      </AuthContext>
    </QueryClientProvider>,
  )
}

const summary = {
  id: 'c1',
  title: 'Which invoices are overdue?',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:05:00Z',
}
const response = {
  answer: 'Two invoices are overdue.',
  status: 'ok' as const,
  as_of: '2026-12-01',
  tool_calls: [],
  citations: [],
  correlation_id: 'corr-1',
}
const detail: ConversationDetail = {
  ...summary,
  messages: [
    {
      id: 'm1',
      role: 'user',
      content: 'Which invoices are overdue?',
      created_at: '2026-12-01T10:00:00Z',
    },
    {
      id: 'm2',
      role: 'assistant',
      content: 'Two invoices are overdue.',
      response,
      created_at: '2026-12-01T10:00:05Z',
    },
  ],
}

async function ask(question: string) {
  fireEvent.change(screen.getByLabelText('Your question'), {
    target: { value: question },
  })
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
  })
}

describe('Saved chats', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('reopens a saved chat and continues it with its context', async () => {
    vi.spyOn(conversationsApi, 'list').mockResolvedValue([summary])
    vi.spyOn(conversationsApi, 'get').mockResolvedValue(detail)
    const stream = vi
      .spyOn(chatApi, 'streamMessage')
      .mockResolvedValue({ ...response, conversation_id: 'c1' })
    renderChat()

    fireEvent.click(screen.getByRole('button', { name: 'History' }))
    fireEvent.click(await screen.findByText('Which invoices are overdue?'))
    expect(
      await screen.findByText('Two invoices are overdue.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await ask('And the largest?')
    expect(stream.mock.calls[0]?.[0]).toEqual({
      message: 'And the largest?',
      history: [
        { role: 'user', content: 'Which invoices are overdue?' },
        { role: 'assistant', content: 'Two invoices are overdue.' },
      ],
      conversation_id: 'c1',
    })
  })

  it('keeps one conversation going until a new chat is started', async () => {
    const stream = vi
      .spyOn(chatApi, 'streamMessage')
      .mockResolvedValue({ ...response, conversation_id: 'c9' })
    renderChat()

    await ask('First?')
    await ask('Second?')
    fireEvent.click(screen.getByRole('button', { name: 'New chat' }))
    await ask('Third?')

    expect(stream.mock.calls.map(([req]) => req.conversation_id)).toEqual([
      undefined,
      'c9',
      undefined,
    ])
  })

  it('asks before deleting and clears the chat on screen if it was that one', async () => {
    vi.spyOn(conversationsApi, 'list').mockResolvedValue([summary])
    vi.spyOn(conversationsApi, 'get').mockResolvedValue(detail)
    const remove = vi.spyOn(conversationsApi, 'remove').mockResolvedValue()
    renderChat()
    fireEvent.click(screen.getByRole('button', { name: 'History' }))
    fireEvent.click(await screen.findByText('Which invoices are overdue?'))
    await screen.findByText('Two invoices are overdue.')

    fireEvent.click(screen.getByRole('button', { name: 'History' }))
    fireEvent.click(await screen.findByRole('button', { name: /^Delete "/ }))
    expect(remove).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: /^Confirm: Delete/ }))

    expect(await screen.findByText(/No saved chats yet/)).toBeInTheDocument()
    expect(remove.mock.calls[0]?.[0]).toBe('c1')
    expect(
      screen.queryByText('Two invoices are overdue.'),
    ).not.toBeInTheDocument()
  })

  it('says so when chats cannot be loaded or opened', async () => {
    vi.spyOn(conversationsApi, 'list')
      .mockRejectedValueOnce(new Error('down'))
      .mockResolvedValue([summary])
    vi.spyOn(conversationsApi, 'get').mockRejectedValue(new Error('gone'))
    renderChat('demo')

    fireEvent.click(screen.getByRole('button', { name: 'History' }))
    expect(
      screen.getByText(/removed after your demo session ends/),
    ).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    fireEvent.click(await screen.findByText('Which invoices are overdue?'))
    expect(
      await screen.findByText(/Could not open this chat/),
    ).toBeInTheDocument()
  })
})

const documents: DocumentList = {
  documents: [
    {
      doc_key: 'DOC-REFUNDS',
      title: 'Refund policy',
      category: 'refunds',
      version: 'v1.0',
      effective_date: '2026-01-01',
      filename: 'refunds.md',
      sections: 4,
    },
  ],
  can_edit: true,
  shown_in_public_demo: false,
}

function chooseFile(file: File) {
  fireEvent.change(screen.getByLabelText('Add a document'), {
    target: { files: [file] },
  })
}

describe('Policy documents', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('demo visitors can read the list but get no way to change it', async () => {
    vi.spyOn(documentsApi, 'list').mockResolvedValue({
      ...documents,
      can_edit: false,
    })
    renderChat('demo')
    fireEvent.click(screen.getByRole('button', { name: 'Documents' }))

    expect(await screen.findByText('Refund policy')).toBeInTheDocument()
    expect(screen.getByText(/Refunds · v1.0 · from Jan 1, 2026/)).toBeVisible()
    expect(screen.queryByLabelText('Add a document')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /^Delete/ }),
    ).not.toBeInTheDocument()
  })

  it('uploads a file with the details typed in, then offers to replace', async () => {
    vi.spyOn(documentsApi, 'list').mockResolvedValue({
      ...documents,
      shown_in_public_demo: true,
    })
    const upload = vi
      .spyOn(documentsApi, 'upload')
      .mockRejectedValueOnce(
        new ApiError('A document named DOC-TRAVEL already exists.', 409, {
          code: 'document_exists',
        }),
      )
      .mockResolvedValueOnce({
        ...documents.documents[0]!,
        title: 'travel rules',
      })
    renderChat()
    fireEvent.click(screen.getByRole('button', { name: 'Documents' }))
    await screen.findByText('Refund policy')
    expect(screen.getByText(/Visitors of the public demo/)).toBeInTheDocument()

    const file = new File(['Book early.'], 'travel-rules.md')
    chooseFile(file)
    expect(await screen.findByLabelText('Title')).toHaveValue('travel rules')
    fireEvent.change(screen.getByLabelText('In effect from'), {
      target: { value: '2026-05-01' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

    fireEvent.click(
      await screen.findByRole('button', { name: /Replace the existing/ }),
    )
    expect(await screen.findByText(/is ready to be cited/)).toBeInTheDocument()
    const details = {
      title: 'travel rules',
      category: 'operating_procedures',
      version: 'v1.0',
      effective_date: '2026-05-01',
    }
    expect(upload.mock.calls.map(([sent]) => sent)).toEqual([
      { file, details, replace: false },
      { file, details, replace: true },
    ])
    await waitFor(() => expect(documentsApi.list).toHaveBeenCalledTimes(2))
  })

  it('reads details from the file when it has them and refuses other files', async () => {
    vi.spyOn(documentsApi, 'list').mockResolvedValue(documents)
    renderChat()
    fireEvent.click(screen.getByRole('button', { name: 'Documents' }))
    await screen.findByText('Refund policy')

    chooseFile(new File(['%PDF'], 'policy.pdf'))
    expect(
      await screen.findByText('Choose a .md or .txt file.'),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Upload' }),
    ).not.toBeInTheDocument()

    chooseFile(new File(['---\ntitle: X\n---\nText'], 'policy.md'))
    expect(await screen.findByText(/are read from the file/)).toBeVisible()
    expect(screen.queryByLabelText('Title')).not.toBeInTheDocument()
  })

  it('sends the file as a form, not as JSON', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(documents.documents[0]), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    await documentsApi.upload({ file: new File(['x'], 'a.md'), replace: true })
    const init = fetchMock.mock.calls[0]?.[1]
    expect(new Headers(init?.headers).has('Content-Type')).toBe(false)
    expect((init?.body as FormData).get('replace')).toBe('true')
  })

  it('checks files before sending them', () => {
    expect(fileProblem(new File([''], 'a.md'))).toMatch(/empty/)
    expect(fileProblem(new File(['x'.repeat(200_001)], 'a.md'))).toMatch(/200/)
    expect(fileProblem(new File(['x'], 'A.TXT'))).toBeNull()
    expect(hasDetailsBlock('---\r\ntitle: X\r\n---\r\nText')).toBe(true)
    expect(hasDetailsBlock('Text\n---\nmore\n---\n')).toBe(false)
  })
})
