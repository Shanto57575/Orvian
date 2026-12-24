import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/auth'
import { companyApi } from '../api/company'
import { AuthContext } from '../context/auth-context'
import type { User } from '../types/auth'
import type { Company, ImportReport } from '../types/company'
import { ChatCard } from './chat/ChatCard'

const user: User = {
  id: 'u1',
  email: 'owner@example.com',
  is_active: true,
  is_verified: true,
  role: 'user',
  auth_provider: 'local',
  created_at: '2026-01-01T00:00:00Z',
}
const currencies = ['EUR', 'USD']
const company: Company = {
  name: 'Northwind',
  currency: 'USD',
  is_demo: false,
  can_manage: true,
  customers: 0,
  invoices: 0,
  payments: 0,
}
const none = { new: 0, updated: 0, unchanged: 0 }
const report: ImportReport = {
  saved: false,
  counts: {
    customers: { ...none, new: 2 },
    invoices: none,
    payments: none,
  },
  issues: [],
  issue_count: 0,
  notices: [],
}

function renderChat() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <AuthContext
        value={{
          user,
          isAuthenticated: true,
          isVerified: true,
          isDemo: false,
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

const csv = (text = 'customer_ref,name\nC-1,Acme\n') =>
  new File([text], 'customers.csv', { type: 'text/csv' })

function chooseCustomers(file = csv()) {
  fireEvent.change(screen.getByLabelText('Customers'), {
    target: { files: [file] },
  })
}

async function openCompany() {
  fireEvent.click(await screen.findByRole('button', { name: 'Company' }))
  return within(screen.getByRole('dialog'))
}

describe('Your company', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('asks a new person to create one before they can ask questions', async () => {
    const get = vi
      .spyOn(companyApi, 'get')
      .mockResolvedValue({ company: null, currencies })
    const create = vi.spyOn(companyApi, 'create').mockResolvedValue(company)
    renderChat()

    const name = await screen.findByLabelText('Company name')
    expect(screen.getByLabelText('Your question')).toBeDisabled()
    expect(screen.getByText(/outside AI providers/)).toBeInTheDocument()

    get.mockResolvedValue({ company, currencies })
    fireEvent.change(name, { target: { value: 'Northwind' } })
    fireEvent.change(screen.getByLabelText('Currency'), {
      target: { value: 'EUR' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create company' }))

    expect(await screen.findByText('Import your records')).toBeInTheDocument()
    expect(create.mock.calls[0]?.[0]).toEqual({
      name: 'Northwind',
      currency: 'EUR',
    })
    expect(screen.getByLabelText('Your question')).toBeEnabled()
  })

  it('checks the files first and imports only after a second click', async () => {
    const get = vi
      .spyOn(companyApi, 'get')
      .mockResolvedValue({ company, currencies })
    const send = vi
      .spyOn(companyApi, 'importFiles')
      .mockImplementation((_files, save) =>
        Promise.resolve({ ...report, saved: save }),
      )
    renderChat()
    const dialog = await openCompany()
    expect(dialog.getByRole('button', { name: 'Check files' })).toBeDisabled()

    chooseCustomers()
    fireEvent.click(dialog.getByRole('button', { name: 'Check files' }))
    expect(
      await dialog.findByText('Customers: 2 new, 0 updated, 0 unchanged'),
    ).toBeInTheDocument()
    expect(send.mock.calls.map(([, save]) => save)).toEqual([false])

    const loads = get.mock.calls.length
    fireEvent.click(dialog.getByRole('button', { name: 'Import' }))
    expect(await dialog.findByText('Imported.')).toBeInTheDocument()
    expect(send.mock.calls.map(([, save]) => save)).toEqual([false, true])
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(loads))
  })

  it('names the row of each problem and offers no import until it is fixed', async () => {
    vi.spyOn(companyApi, 'get').mockResolvedValue({ company, currencies })
    vi.spyOn(companyApi, 'importFiles').mockResolvedValue({
      ...report,
      issue_count: 60,
      issues: [
        {
          file: 'invoices',
          row: 14,
          column: 'due_date',
          message: 'The due date is before the issue date.',
        },
      ],
    })
    renderChat()
    const dialog = await openCompany()
    chooseCustomers()
    fireEvent.click(dialog.getByRole('button', { name: 'Check files' }))

    expect(
      await dialog.findByText('Invoices, row 14, due_date:'),
    ).toBeInTheDocument()
    expect(dialog.getByText(/^60 problems found/)).toBeInTheDocument()
    expect(dialog.queryByRole('button', { name: 'Import' })).toBeNull()
    expect(dialog.getByRole('button', { name: 'Check files' })).toBeDisabled()

    // Choosing the corrected file starts over.
    chooseCustomers()
    expect(dialog.queryByText(/problems found/)).toBeNull()
    expect(dialog.getByRole('button', { name: 'Check files' })).toBeEnabled()
  })

  it('explains a file that was edited after it was chosen', async () => {
    const file = csv()
    // jsdom has no arrayBuffer(); browsers reject it for a file that changed on disk.
    file.arrayBuffer = () => Promise.reject(new Error('NotReadable'))
    await expect(
      companyApi.importFiles({ customers: file }, false),
    ).rejects.toThrow('customers.csv has changed. Choose it again.')
  })

  it('deletes the company only after its name is typed', async () => {
    const get = vi
      .spyOn(companyApi, 'get')
      .mockResolvedValue({ company, currencies })
    const remove = vi
      .spyOn(companyApi, 'remove')
      .mockRejectedValueOnce(
        new ApiError('Please try again.', 409, 'Please try again.'),
      )
      .mockResolvedValue()
    renderChat()
    const dialog = await openCompany()
    fireEvent.click(dialog.getByRole('button', { name: /Delete my company/ }))
    const confirm = dialog.getByRole('button', { name: 'Delete company' })
    expect(confirm).toBeDisabled()

    fireEvent.change(dialog.getByLabelText('Type Northwind to confirm'), {
      target: { value: 'Northwind' },
    })
    fireEvent.click(confirm)
    expect(await dialog.findByText('Please try again.')).toBeInTheDocument()

    get.mockResolvedValue({ company: null, currencies })
    await act(async () => {
      fireEvent.click(dialog.getByRole('button', { name: 'Delete company' }))
    })
    expect(remove.mock.calls[0]?.[0]).toBe('Northwind')
    expect(await screen.findByLabelText('Company name')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
