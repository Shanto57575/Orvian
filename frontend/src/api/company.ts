import { ApiError, apiRequest } from './auth'
import type {
  Company,
  CompanyStatus,
  ImportFiles,
  ImportReport,
} from '../types/company'

const BASE = '/api/v1/company'

export const companyApi = {
  get(): Promise<CompanyStatus> {
    return apiRequest<CompanyStatus>(BASE)
  },
  async create(details: { name: string; currency: string }): Promise<Company> {
    try {
      return await apiRequest<Company>(BASE, {
        method: 'POST',
        body: JSON.stringify(details),
      })
    } catch (err) {
      // Field-level validation errors arrive as a list, which is not readable as is.
      if (err instanceof ApiError && Array.isArray(err.detail)) {
        throw new ApiError(
          'Use 2 to 100 characters for the name.',
          err.status,
          err.detail,
        )
      }
      throw err
    }
  },
  /** Check the files, and store their rows only when `save` is true and all are correct. */
  async importFiles(files: ImportFiles, save: boolean): Promise<ImportReport> {
    const body = new FormData()
    for (const [name, file] of Object.entries(files)) {
      let content: ArrayBuffer
      try {
        content = await file.arrayBuffer()
      } catch {
        // Browsers refuse to read a file that was edited after it was chosen.
        throw new Error(`${file.name} has changed. Choose it again.`)
      }
      body.append(name, new Blob([content], { type: 'text/csv' }), file.name)
    }
    body.append('save', String(save))
    return apiRequest<ImportReport>(`${BASE}/import`, { method: 'POST', body })
  },
  remove(name: string): Promise<void> {
    return apiRequest<void>(`${BASE}/delete`, {
      method: 'POST',
      body: JSON.stringify({ name }),
    })
  },
}
