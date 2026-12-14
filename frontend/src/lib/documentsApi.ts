import api from './api'

/** Documents of any entity (mirrors backend/schemas/entity_document.py). */
export interface EntityDocument {
  id: number
  file_name: string | null
  /** Short-lived signed links: ask for the list again instead of keeping them. */
  preview_url: string
  download_url: string
  uploaded_at: string
  uploaded_by: { id: number; full_name: string } | null
}

/** Where a list of documents comes from; the documents UI knows nothing else about its owner. */
export interface DocumentsSource {
  list: () => Promise<EntityDocument[]>
  upload: (files: File[]) => Promise<EntityDocument[]>
  remove: (documentId: number) => Promise<void>
}

/** The source of a standard ".../documents" resource: GET, multipart POST, DELETE /{id}. */
export function documentsSource(url: string): DocumentsSource {
  return {
    list: () => api.get<EntityDocument[]>(url).then((r) => r.data),
    upload: (files) => {
      const form = new FormData()
      for (const file of files) form.append('files', file)
      return api.post<EntityDocument[]>(url, form).then((r) => r.data)
    },
    remove: async (documentId) => { await api.delete(`${url}/${documentId}`) },
  }
}
