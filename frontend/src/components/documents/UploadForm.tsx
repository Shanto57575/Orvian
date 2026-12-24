import { useRef, useState, type SubmitEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Upload } from 'lucide-react'
import { documentsApi, isDocumentExistsError } from '../../api/documents'
import {
  POLICY_CATEGORIES,
  fileProblem,
  hasDetailsBlock,
} from '../../lib/documents'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { SelectField, TextField } from '../ui/Field'

const EMPTY = {
  title: '',
  category: 'operating_procedures',
  version: 'v1.0',
  effective_date: '',
}

export function UploadForm({
  shownInPublicDemo,
  onUploaded,
}: {
  shownInPublicDemo: boolean
  onUploaded: () => Promise<unknown>
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [ownDetails, setOwnDetails] = useState(false)
  const [details, setDetails] = useState(EMPTY)

  const upload = useMutation({
    mutationFn: documentsApi.upload,
    onSuccess: async () => {
      if (inputRef.current) inputRef.current.value = ''
      setFile(null)
      setOwnDetails(false)
      setDetails(EMPTY)
      await onUploaded()
    },
  })

  const chooseFile = async (chosen: File | undefined) => {
    upload.reset()
    const found = chosen ? fileProblem(chosen) : null
    setProblem(found)
    setFile(null)
    if (!chosen || found) return
    try {
      setOwnDetails(hasDetailsBlock(await chosen.text()))
    } catch {
      setProblem('This file could not be read. Choose it again.')
      return
    }
    setFile(chosen)
    setDetails((prev) => ({
      ...prev,
      title:
        prev.title ||
        chosen.name.replace(/\.(md|txt)$/i, '').replace(/[-_]+/g, ' '),
    }))
  }

  const send = (replace = false) => {
    if (!file || upload.isPending) return
    upload.mutate({ file, details: ownDetails ? undefined : details, replace })
  }

  const set = (name: keyof typeof EMPTY) => (value: string) =>
    setDetails((prev) => ({ ...prev, [name]: value }))

  return (
    <form
      onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
        event.preventDefault()
        send()
      }}
      className="mt-5 space-y-4 border-t border-line pt-5"
    >
      <div>
        <label
          htmlFor="document-file"
          className="mb-1.5 block text-[13px] font-semibold text-ink-soft"
        >
          Add a document
        </label>
        <input
          ref={inputRef}
          id="document-file"
          type="file"
          accept=".md,.txt,text/markdown,text/plain"
          disabled={upload.isPending}
          onChange={(e) => void chooseFile(e.target.files?.[0])}
          aria-describedby="document-file-hint"
          className="block w-full cursor-pointer rounded-xl border border-line-strong bg-surface text-sm text-ink-soft file:mr-3 file:cursor-pointer file:border-0 file:bg-sand file:px-4 file:py-2.5 file:text-sm file:font-semibold file:text-ink disabled:cursor-not-allowed disabled:opacity-60"
        />
        <p
          id="document-file-hint"
          className="mt-1.5 text-xs leading-relaxed text-ink-faint"
        >
          Plain text or Markdown, up to 200 KB. Its text is sent to the AI
          provider to answer questions.
        </p>
      </div>

      {shownInPublicDemo && (
        <Alert tone="warning">
          Visitors of the public demo can read answers from these documents. Do
          not upload anything private.
        </Alert>
      )}
      {problem && <Alert tone="error">{problem}</Alert>}

      {file && ownDetails && (
        <p className="text-[13px] text-ink-muted">
          Title, category, version and date are read from the file.
        </p>
      )}
      {file && !ownDetails && (
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            id="document-title"
            label="Title"
            value={details.title}
            onChange={(e) => set('title')(e.target.value)}
            maxLength={200}
            required
            disabled={upload.isPending}
          />
          <SelectField
            id="document-category"
            label="Category"
            value={details.category}
            onChange={(e) => set('category')(e.target.value)}
            disabled={upload.isPending}
          >
            {Object.entries(POLICY_CATEGORIES).map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </SelectField>
          <TextField
            id="document-date"
            label="In effect from"
            type="date"
            value={details.effective_date}
            onChange={(e) => set('effective_date')(e.target.value)}
            required
            disabled={upload.isPending}
          />
          <TextField
            id="document-version"
            label="Version"
            value={details.version}
            onChange={(e) => set('version')(e.target.value)}
            maxLength={20}
            required
            disabled={upload.isPending}
          />
        </div>
      )}

      {upload.isError && (
        <Alert tone="error">
          {upload.error.message}
          {isDocumentExistsError(upload.error) && (
            <Button
              variant="secondary"
              size="sm"
              className="mt-2 flex"
              onClick={() => send(true)}
            >
              Replace the existing document
            </Button>
          )}
        </Alert>
      )}
      {upload.isSuccess && (
        <Alert tone="success">
          “{upload.data.title}” is ready to be cited in answers.
        </Alert>
      )}

      {file && (
        <Button
          type="submit"
          loading={upload.isPending}
          loadingText="Reading the document…"
          icon={<Upload className="h-4 w-4" aria-hidden />}
        >
          Upload
        </Button>
      )}
    </form>
  )
}
