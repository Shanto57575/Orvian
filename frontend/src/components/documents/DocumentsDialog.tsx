import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText } from 'lucide-react'
import { documentsApi } from '../../api/documents'
import { POLICY_CATEGORIES } from '../../lib/documents'
import { formatDay, plural } from '../../lib/format'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { ConfirmDelete } from '../ui/ConfirmDelete'
import { Modal, ModalHeader } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'
import { UploadForm } from './UploadForm'

const TITLE_ID = 'documents-title'
const QUERY_KEY = ['documents']

/** The policy documents answers can cite. Members can add and delete them. */
export function DocumentsDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const list = useQuery({
    queryKey: QUERY_KEY,
    queryFn: documentsApi.list,
    gcTime: 0,
  })
  const refresh = () => queryClient.invalidateQueries({ queryKey: QUERY_KEY })
  const remove = useMutation({
    mutationFn: documentsApi.remove,
    onSettled: refresh,
  })

  return (
    <Modal open onClose={onClose} labelledBy={TITLE_ID} className="max-w-xl">
      <ModalHeader
        id={TITLE_ID}
        title="Policy documents"
        icon={<FileText aria-hidden />}
        description="Answers about company policy quote and cite only these."
      />
      {remove.isError && (
        <Alert tone="error" className="mb-3">
          Could not delete this document. Please try again.
        </Alert>
      )}
      {list.isPending ? (
        <p
          role="status"
          className="flex items-center gap-2 py-4 text-sm text-ink-muted"
        >
          <Spinner className="text-brand-600" />
          Loading documents…
        </p>
      ) : list.isError ? (
        <Alert tone="error">
          Could not load the documents.{' '}
          <Button variant="link" onClick={() => void list.refetch()}>
            Try again
          </Button>
        </Alert>
      ) : (
        <>
          {list.data.documents.length === 0 ? (
            <p className="py-2 text-sm text-ink-muted">No documents yet.</p>
          ) : (
            <ul className="max-h-[38dvh] divide-y divide-line overflow-y-auto rounded-xl border border-line">
              {list.data.documents.map((doc) => (
                <li
                  key={doc.doc_key}
                  className="flex items-center gap-2 px-3 py-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-ink">
                      {doc.title}
                    </p>
                    <p className="text-xs text-ink-muted">
                      {POLICY_CATEGORIES[doc.category] ?? doc.category} ·{' '}
                      {doc.version} · from {formatDay(doc.effective_date)} ·{' '}
                      {plural(doc.sections, 'section')}
                    </p>
                  </div>
                  {list.data.can_edit && (
                    <ConfirmDelete
                      label={`Delete "${doc.title}"`}
                      pending={
                        remove.isPending && remove.variables === doc.doc_key
                      }
                      disabled={remove.isPending}
                      onDelete={() => remove.mutate(doc.doc_key)}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
          {list.data.can_edit ? (
            <UploadForm
              shownInPublicDemo={list.data.shown_in_public_demo}
              onUploaded={refresh}
            />
          ) : (
            <p className="mt-4 text-[13px] text-ink-muted">
              This account can read these documents but not change them.
            </p>
          )}
        </>
      )}
    </Modal>
  )
}
