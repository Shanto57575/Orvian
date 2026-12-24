import { useState, type SubmitEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Upload } from 'lucide-react'
import { companyApi } from '../../api/company'
import { plural } from '../../lib/format'
import type {
  ImportFile,
  ImportFiles,
  ImportIssue,
  ImportReport,
} from '../../types/company'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'

const FILES: { name: ImportFile; label: string }[] = [
  { name: 'customers', label: 'Customers' },
  { name: 'invoices', label: 'Invoices' },
  { name: 'payments', label: 'Payments' },
]

function where({ file, row, column }: ImportIssue): string {
  const parts = [FILES.find((f) => f.name === file)?.label ?? file]
  if (row !== null) parts.push(`row ${row}`)
  if (column !== null) parts.push(column)
  return parts.join(', ')
}

function Report({ report }: { report: ImportReport }) {
  const rows = FILES.map(({ name, label }) => ({
    label,
    ...report.counts[name],
  })).filter((r) => r.new + r.updated + r.unchanged > 0)
  if (report.issue_count > 0) {
    return (
      <Alert tone="error">
        <p className="font-semibold">
          {plural(report.issue_count, 'problem')} found. Nothing was imported.
          Fix the file and choose it again.
        </p>
        <ul className="mt-2 max-h-52 space-y-1.5 overflow-y-auto">
          {report.issues.map((issue, index) => (
            <li key={index}>
              <span className="font-semibold">{where(issue)}:</span>{' '}
              {issue.message}
            </li>
          ))}
        </ul>
        {report.issue_count > report.issues.length && (
          <p className="mt-2">Showing the first {report.issues.length}.</p>
        )}
      </Alert>
    )
  }
  return (
    <Alert tone={report.saved ? 'success' : 'info'}>
      <p className="font-semibold">
        {report.saved ? 'Imported.' : 'No problems found. Ready to import:'}
      </p>
      <ul className="mt-1">
        {rows.map((r) => (
          <li key={r.label}>
            {r.label}: {r.new} new, {r.updated} updated, {r.unchanged} unchanged
          </li>
        ))}
      </ul>
      {report.notices.map((notice) => (
        <p key={notice} className="mt-2">
          {notice}
        </p>
      ))}
    </Alert>
  )
}

/** Choose CSV files, see what they would change or what is wrong, then import them. */
export function ImportForm({
  onImported,
}: {
  onImported: () => Promise<unknown>
}) {
  const [files, setFiles] = useState<ImportFiles>({})
  const send = useMutation({
    mutationFn: ({ save }: { save: boolean }) =>
      companyApi.importFiles(files, save),
    onSuccess: async (report) => {
      if (report.saved) await onImported()
    },
  })
  const report = send.data
  const canSave = report !== undefined && !report.saved && !report.issue_count

  const choose = (name: ImportFile, file: File | undefined) => {
    send.reset()
    setFiles(({ [name]: _previous, ...others }) =>
      file ? { ...others, [name]: file } : others,
    )
  }

  return (
    <form
      onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
        event.preventDefault()
        send.mutate({ save: canSave })
      }}
      className="space-y-4"
    >
      <div>
        <h3 className="text-sm font-bold text-ink">Import CSV files</h3>
        <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
          Start from the templates. Dates are YYYY-MM-DD and totals include tax.
          Importing a file again updates its records instead of adding them
          twice.
        </p>
      </div>
      {FILES.map(({ name, label }) => (
        <div key={name}>
          <div className="mb-1.5 flex items-baseline justify-between gap-3">
            <label
              htmlFor={`import-${name}`}
              className="text-[13px] font-semibold text-ink-soft"
            >
              {label}
            </label>
            <a
              href={`/templates/${name}.csv`}
              download={`${name}.csv`}
              className="cursor-pointer text-xs font-semibold text-brand-700 underline-offset-4 hover:underline"
            >
              {label} template
            </a>
          </div>
          <input
            id={`import-${name}`}
            type="file"
            accept=".csv,text/csv"
            disabled={send.isPending}
            // Cleared first, so choosing the same corrected file again counts as a change.
            onClick={(e) => {
              e.currentTarget.value = ''
              choose(name, undefined)
            }}
            onChange={(e) => choose(name, e.target.files?.[0])}
            className="block w-full cursor-pointer rounded-xl border border-line-strong bg-surface text-sm text-ink-soft file:mr-3 file:cursor-pointer file:border-0 file:bg-sand file:px-4 file:py-2.5 file:text-sm file:font-semibold file:text-ink disabled:cursor-not-allowed disabled:opacity-60"
          />
        </div>
      ))}
      <div role="status">
        {report && <Report report={report} />}
        {send.isError && <Alert tone="error">{send.error.message}</Alert>}
      </div>
      {!report?.saved && (
        <Button
          type="submit"
          loading={send.isPending}
          loadingText={canSave ? 'Importing…' : 'Checking…'}
          disabled={
            Object.keys(files).length === 0 || Boolean(report?.issue_count)
          }
          icon={<Upload className="h-4 w-4" aria-hidden />}
        >
          {canSave ? 'Import' : 'Check files'}
        </Button>
      )}
    </form>
  )
}
