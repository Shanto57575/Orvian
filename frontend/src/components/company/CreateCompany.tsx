import { useState, type SubmitEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Building2 } from 'lucide-react'
import { companyApi } from '../../api/company'
import { useAuth } from '../../context/useAuth'
import { companyKey } from '../../context/useCompany'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { SelectField, TextField } from '../ui/Field'
import { AiDataNotice } from './AiDataNotice'

/** The first step after signing up: name the company whose records will be analyzed. */
export function CreateCompany({ currencies }: { currencies: string[] }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [currency, setCurrency] = useState('USD')
  const create = useMutation({
    mutationFn: companyApi.create,
    // Refetched on failure too: another tab may have created it already.
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: companyKey(user?.id) }),
  })

  return (
    <form
      onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
        event.preventDefault()
        create.mutate({ name, currency })
      }}
      className="mx-auto max-w-2xl space-y-4 pt-2"
    >
      <div>
        <h3 className="text-lg font-bold tracking-tight text-ink">
          Create your company
        </h3>
        <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
          It is private to you. Next you import customers, invoices and payments
          from CSV files.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_140px]">
        <TextField
          id="company-name"
          label="Company name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoComplete="organization"
          minLength={2}
          maxLength={100}
          required
          disabled={create.isPending}
        />
        <SelectField
          id="company-currency"
          label="Currency"
          value={currency}
          onChange={(e) => setCurrency(e.target.value)}
          disabled={create.isPending}
        >
          {currencies.map((code) => (
            <option key={code}>{code}</option>
          ))}
        </SelectField>
      </div>
      <p className="text-xs leading-relaxed text-ink-faint">
        All invoices use this currency. It cannot be changed later.
      </p>
      <AiDataNotice />
      {create.isError && <Alert tone="error">{create.error.message}</Alert>}
      <Button
        type="submit"
        loading={create.isPending}
        loadingText="Creating…"
        icon={<Building2 className="h-4 w-4" aria-hidden />}
      >
        Create company
      </Button>
    </form>
  )
}
