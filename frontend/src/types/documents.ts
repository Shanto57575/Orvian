/** Mirrors backend/app/schemas/documents.py. */
export interface DocumentSummary {
  doc_key: string
  title: string
  category: string
  version: string
  effective_date: string
  filename: string
  sections: number
}

export interface DocumentList {
  documents: DocumentSummary[]
  can_edit: boolean
  /** These documents also answer visitors of the public demo. */
  shown_in_public_demo: boolean
}

export interface DocumentUpload {
  file: File
  /** Omitted when the file starts with its own details block. */
  details?: {
    title: string
    category: string
    version: string
    effective_date: string
  }
  replace?: boolean
}
