import { useState, type SubmitEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { companyApi } from '../../api/company'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { TextField } from '../ui/Field'

/** Deleting needs the name typed out: it removes everything and cannot be undone. */
export function DeleteCompany({
  name,
  onDeleted,
}: {
  name: string
  onDeleted: () => Promise<unknown>
}) {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const remove = useMutation({
    mutationFn: companyApi.remove,
    onSuccess: onDeleted,
  })

  if (!open) {
    return (
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        Delete my company…
      </Button>
    )
  }
  return (
    <form
      onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
        event.preventDefault()
        remove.mutate(typed)
      }}
      className="space-y-3"
    >
      <p className="text-[13px] leading-relaxed text-ink-soft">
        This permanently deletes {name} with its customers, invoices, payments,
        documents and saved chats. It cannot be undone. You keep your login.
      </p>
      <TextField
        id="delete-company-name"
        label={`Type ${name} to confirm`}
        value={typed}
        onChange={(e) => setTyped(e.target.value)}
        autoComplete="off"
        disabled={remove.isPending}
      />
      {remove.isError && <Alert tone="error">{remove.error.message}</Alert>}
      <div className="flex gap-2">
        <Button
          type="submit"
          size="sm"
          loading={remove.isPending}
          loadingText="Deleting…"
          disabled={typed.trim() !== name}
          className="bg-rose-700 hover:bg-rose-800 active:bg-rose-900"
        >
          Delete company
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            setOpen(false)
            setTyped('')
          }}
          disabled={remove.isPending}
        >
          Keep it
        </Button>
      </div>
    </form>
  )
}
