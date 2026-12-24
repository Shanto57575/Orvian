export interface Company {
  name: string
  currency: string
  is_demo: boolean
  /** False for the public demo company, which nobody can change. */
  can_manage: boolean
  customers: number
  invoices: number
  payments: number
}

export interface CompanyStatus {
  /** Null until the person creates one. */
  company: Company | null
  currencies: string[]
}

export type ImportFile = 'customers' | 'invoices' | 'payments'

export type ImportFiles = Partial<Record<ImportFile, File>>

export interface ImportIssue {
  file: ImportFile
  /** The spreadsheet row (the header is row 1), or null when the whole file is refused. */
  row: number | null
  column: string | null
  message: string
}

export interface ImportReport {
  saved: boolean
  counts: Record<
    ImportFile,
    { new: number; updated: number; unchanged: number }
  >
  /** The first problems found; `issue_count` is how many there are. */
  issues: ImportIssue[]
  issue_count: number
  notices: string[]
}
