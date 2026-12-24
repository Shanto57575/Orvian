import { useState } from 'react'
import { Trash2 } from 'lucide-react'
import { Button } from './Button'

/** A delete button that asks once more in place, since deleting cannot be undone. */
export function ConfirmDelete({
  label,
  onDelete,
  pending,
  disabled,
}: {
  /** What is deleted, for screen readers, e.g. `Delete "Refund policy"`. */
  label: string
  onDelete: () => void
  pending: boolean
  disabled?: boolean
}) {
  const [asking, setAsking] = useState(false)
  if (asking || pending) {
    return (
      <span className="flex shrink-0 items-center gap-1">
        <Button
          size="sm"
          autoFocus
          onClick={() => {
            setAsking(false)
            onDelete()
          }}
          loading={pending}
          aria-label={`Confirm: ${label}`}
          className="bg-rose-700 hover:bg-rose-800 active:bg-rose-900"
        >
          Delete
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => setAsking(false)}
          disabled={pending}
        >
          Keep
        </Button>
      </span>
    )
  }
  return (
    <Button
      size="icon"
      variant="ghost"
      aria-label={label}
      title="Delete"
      disabled={disabled}
      onClick={() => setAsking(true)}
      icon={<Trash2 className="h-4 w-4" aria-hidden />}
    />
  )
}
