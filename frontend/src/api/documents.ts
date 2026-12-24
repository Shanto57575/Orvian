import { ApiError, apiRequest } from './auth'
import type {
  DocumentList,
  DocumentSummary,
  DocumentUpload,
} from '../types/documents'

const BASE = '/api/v1/documents'

/** True when the upload was refused only because the document already exists. */
export function isDocumentExistsError(err: unknown): boolean {
  if (!(err instanceof ApiError) || err.status !== 409) return false
  const detail = err.detail
  return (
    typeof detail === 'object' &&
    detail !== null &&
    (detail as { code?: unknown }).code === 'document_exists'
  )
}

export const documentsApi = {
  list(): Promise<DocumentList> {
    return apiRequest<DocumentList>(BASE)
  },
  async upload(upload: DocumentUpload): Promise<DocumentSummary> {
    const body = new FormData()
    body.append('file', upload.file)
    for (const [name, value] of Object.entries(upload.details ?? {})) {
      body.append(name, value)
    }
    if (upload.replace) body.append('replace', 'true')
    try {
      return await apiRequest<DocumentSummary>(BASE, { method: 'POST', body })
    } catch (err) {
      // Field-level validation errors arrive as a list, which is not readable as is.
      if (err instanceof ApiError && Array.isArray(err.detail)) {
        throw new ApiError(
          'Some details are not valid. Check them and try again.',
          err.status,
          err.detail,
        )
      }
      throw err
    }
  },
  remove(docKey: string): Promise<void> {
    return apiRequest<void>(`${BASE}/${encodeURIComponent(docKey)}`, {
      method: 'DELETE',
    })
  },
}
