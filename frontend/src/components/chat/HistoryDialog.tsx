import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { History } from 'lucide-react'
import { conversationsApi } from '../../api/conversations'
import { formatDateTime } from '../../lib/format'
import type {
  ConversationDetail,
  ConversationSummary,
} from '../../types/conversations'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { ConfirmDelete } from '../ui/ConfirmDelete'
import { Modal, ModalHeader } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'

const TITLE_ID = 'history-title'
const QUERY_KEY = ['conversations']

interface HistoryDialogProps {
  onClose: () => void
  onOpenConversation: (conversation: ConversationDetail) => void
  onDeleted: (id: string) => void
  isDemo: boolean
}

/** Saved chats: open one to continue it, or delete it. Mounted only while open. */
export function HistoryDialog({
  onClose,
  onOpenConversation,
  onDeleted,
  isDemo,
}: HistoryDialogProps) {
  const queryClient = useQueryClient()
  // Never kept after closing: the next person on this browser must not see it.
  const list = useQuery({
    queryKey: QUERY_KEY,
    queryFn: conversationsApi.list,
    gcTime: 0,
  })
  const open = useMutation({
    mutationFn: conversationsApi.get,
    onSuccess: onOpenConversation,
  })
  const remove = useMutation({
    mutationFn: conversationsApi.remove,
    onSuccess: (_result, id) => {
      queryClient.setQueryData<ConversationSummary[]>(QUERY_KEY, (items) =>
        items?.filter((item) => item.id !== id),
      )
      onDeleted(id)
    },
  })
  const busy = open.isPending || remove.isPending
  const failure = open.error
    ? 'Could not open this chat. It may have been deleted.'
    : remove.error
      ? 'Could not delete this chat. Please try again.'
      : null

  return (
    <Modal open onClose={onClose} labelledBy={TITLE_ID} className="max-w-lg">
      <ModalHeader
        id={TITLE_ID}
        title="Your chats"
        icon={<History aria-hidden />}
        description={
          isDemo
            ? 'Only you can see these. They are removed after your demo session ends.'
            : 'Only you can see these.'
        }
      />
      {failure && (
        <Alert tone="error" className="mb-3">
          {failure}
        </Alert>
      )}
      {list.isPending ? (
        <p
          role="status"
          className="flex items-center gap-2 py-4 text-sm text-ink-muted"
        >
          <Spinner className="text-brand-600" />
          Loading your chats…
        </p>
      ) : list.isError ? (
        <Alert tone="error">
          Could not load your chats.{' '}
          <Button variant="link" onClick={() => void list.refetch()}>
            Try again
          </Button>
        </Alert>
      ) : list.data.length === 0 ? (
        <p className="py-4 text-sm text-ink-muted">
          No saved chats yet. Ask a question and it will appear here.
        </p>
      ) : (
        <ul className="-mx-2 max-h-[55dvh] space-y-1 overflow-y-auto">
          {list.data.map((item) => (
            <li
              key={item.id}
              className="flex items-center gap-1 rounded-xl pr-1 hover:bg-sand/70"
            >
              <button
                type="button"
                disabled={busy}
                onClick={() => open.mutate(item.id)}
                className="cursor-pointer min-w-0 flex-1 rounded-xl px-3 py-2.5 text-left disabled:cursor-not-allowed disabled:opacity-60"
              >
                <span className="block truncate text-sm font-semibold text-ink">
                  {item.title}
                </span>
                <span className="block text-xs text-ink-muted">
                  {formatDateTime(item.updated_at)}
                </span>
              </button>
              <ConfirmDelete
                label={`Delete "${item.title}"`}
                pending={remove.isPending && remove.variables === item.id}
                disabled={busy}
                onDelete={() => remove.mutate(item.id)}
              />
            </li>
          ))}
        </ul>
      )}
    </Modal>
  )
}
