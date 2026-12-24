/** Policy categories the backend accepts, with the names people see. */
export const POLICY_CATEGORIES: Record<string, string> = {
  payment_terms: 'Payment terms',
  collections: 'Collections',
  refunds: 'Refunds',
  credit_policy: 'Credit policy',
  operating_procedures: 'Operating procedures',
}

export const MAX_UPLOAD_BYTES = 200_000

/** Why a chosen file cannot be uploaded, or null. The server checks again. */
export function fileProblem(file: File): string | null {
  if (!/\.(md|txt)$/i.test(file.name)) {
    return 'Choose a .md or .txt file.'
  }
  if (file.size === 0) return 'This file is empty.'
  if (file.size > MAX_UPLOAD_BYTES) return 'Choose a file of at most 200 KB.'
  return null
}

/** Whether the file begins with its own details block (title, category and so on). */
export function hasDetailsBlock(text: string): boolean {
  return /^\uFEFF?\s*---[^\S\n]*\r?\n[\s\S]*?\n---[^\S\n]*\r?\n/.test(text)
}
