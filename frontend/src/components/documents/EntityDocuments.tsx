import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState, type ReactNode } from 'react'
import { AlertTriangle, Download, Eye, FileImage, FileText, Loader2, Paperclip, Trash2, Upload } from 'lucide-react'
import ConfirmationModal from '../ConfirmationModal'
import DocumentViewerModal from '../DocumentViewerModal'
import { extractErrorMessage } from '../../lib/apiError'
import type { DocumentsSource, EntityDocument } from '../../lib/documentsApi'
import { cn } from '../../lib/utils'

interface Props {
  /** Keep it stable (useMemo): a new source loads the list again. */
  source: DocumentsSource
  title?: string
  canChange: boolean
  /** Documents are expected here and there are none. */
  missing?: boolean
  missingText?: string
  emptyText?: string
  /** Extra content beside the title, e.g. a step's state. */
  aside?: ReactNode
  /** After an upload or a deletion. */
  onChanged?: () => void
  errorMessage?: (error: unknown, fallback: string) => string
  className?: string
}

export interface EntityDocumentsHandle {
  /** Open the file chooser (from a button elsewhere on the page). */
  pickFiles: () => void
}

const ICON = 'flex h-9 w-9 items-center justify-center rounded-lg text-gray-500 transition hover:bg-gray-100 hover:text-gray-900 ' +
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 disabled:opacity-40 dark:hover:bg-gray-700 dark:hover:text-white'

const IMAGE = /\.(jpe?g|png|gif|webp|svg)$/i

const nameOf = (doc: EntityDocument) => doc.file_name || `מסמך ${doc.id}`

function uploadedLabel(doc: EntityDocument): string {
  const when = new Date(doc.uploaded_at).toLocaleString('he-IL', { dateStyle: 'short', timeStyle: 'short' })
  return doc.uploaded_by ? `${when} · ${doc.uploaded_by.full_name}` : when
}

/**
 * The documents of any entity: list, view, download, upload (button or drag and drop) and a
 * confirmed, permanent deletion. Everything about the owner comes from `source`, so the same
 * component serves a report cycle today and a process step later.
 */
const EntityDocuments = forwardRef<EntityDocumentsHandle, Props>(function EntityDocuments({
  source, title = 'מסמכים', canChange, missing = false, missingText = 'חסר מסמך', emptyText = 'אין מסמכים.', aside,
  onChanged, errorMessage = extractErrorMessage, className,
}, ref) {
  const [documents, setDocuments] = useState<EntityDocument[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [viewing, setViewing] = useState<EntityDocument | null>(null)
  const [deleting, setDeleting] = useState<EntityDocument | null>(null)
  const input = useRef<HTMLInputElement>(null)

  useImperativeHandle(ref, () => ({ pickFiles: () => input.current?.click() }), [])

  useEffect(() => {
    let alive = true
    setDocuments(null)
    setError(null)
    source.list()
      .then((list) => { if (alive) setDocuments(list) })
      .catch((err) => { if (alive) { setDocuments([]); setError(errorMessage(err, 'טעינת המסמכים נכשלה')) } })
    return () => { alive = false }
  }, [source]) // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    setBusy(true)
    setError(null)
    try {
      await action()
      setDocuments(await source.list())
      onChanged?.()
    } catch (err) {
      setError(errorMessage(err, fallback))
    } finally {
      setBusy(false)
      setDeleting(null)
    }
  }

  const upload = (files: FileList | null) => {
    const chosen = Array.from(files ?? [])
    if (input.current) input.current.value = ''      // the same file can be chosen again
    if (chosen.length > 0 && canChange && !busy) void run(() => source.upload(chosen), 'העלאת הקבצים נכשלה')
  }

  /** The links expire, and the page may be open for long: fetch fresh ones when they are used. */
  const withFreshLinks = useCallback(async (doc: EntityDocument, use: (fresh: EntityDocument) => void) => {
    setError(null)
    try {
      const list = await source.list()
      setDocuments(list)
      const fresh = list.find((d) => d.id === doc.id)
      if (fresh) use(fresh)
      else setError('המסמך כבר נמחק.')
    } catch (err) {
      setError(errorMessage(err, 'פתיחת המסמך נכשלה'))
    }
  }, [source, errorMessage])

  const download = (doc: EntityDocument) => withFreshLinks(doc, (fresh) => {
    const link = document.createElement('a')
    link.href = fresh.download_url
    link.download = nameOf(fresh)
    link.rel = 'noopener'
    link.click()
  })

  return (
    <section aria-label={title} className={cn('transition-colors', dragging && 'bg-blue-50 dark:bg-blue-950/30', className)}
      onDragOver={(e) => { if (canChange) { e.preventDefault(); setDragging(true) } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false) }}
      onDrop={(e) => { if (canChange) { e.preventDefault(); setDragging(false); upload(e.dataTransfer.files) } }}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="flex items-center gap-2 text-base font-bold text-gray-900 dark:text-white">
            <Paperclip className="h-4 w-4 text-gray-400" aria-hidden />{title}
            {documents !== null && documents.length > 0 && <span className="text-sm font-medium text-gray-500">({documents.length})</span>}
          </h2>
          {aside}
        </div>
        {canChange && (
          <button type="button" disabled={busy} onClick={() => input.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 disabled:opacity-60 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200 dark:hover:bg-gray-700">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <Upload className="h-4 w-4" aria-hidden />}
            {busy ? 'מעדכן…' : 'העלאת מסמכים'}
          </button>
        )}
        <input ref={input} type="file" multiple className="hidden" aria-label={`בחירת קבצים: ${title}`} disabled={busy}
          onChange={(e) => upload(e.target.files)} />
      </div>

      {error && (
        <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">{error}</div>
      )}

      {documents === null ? (
        <div className="mt-3 h-10 animate-pulse rounded-lg bg-gray-100 dark:bg-gray-700" aria-busy />
      ) : documents.length === 0 && missing ? (
        // its own key: not a recolored loading bar (the app animates every color change)
        <div key="missing" className="mt-3 flex items-center gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="h-6 w-6 flex-shrink-0" aria-hidden />
          <div>
            <p className="text-lg font-bold">{missingText}</p>
            {canChange && <p className="text-sm">אפשר לגרור לכאן קבצים או ללחוץ על "העלאת מסמכים".</p>}
          </div>
        </div>
      ) : documents.length === 0 ? (
        <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">{emptyText}{canChange && ' אפשר לגרור לכאן קבצים.'}</p>
      ) : (
        <ul className="mt-2 divide-y divide-gray-100 dark:divide-gray-700">
          {documents.map((doc) => {
            const name = nameOf(doc)
            const Icon = IMAGE.test(name) ? FileImage : FileText
            return (
              <li key={doc.id} className="flex items-center gap-3 py-2">
                <span className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-600 dark:bg-blue-950/40 dark:text-blue-300">
                  <Icon className="h-4 w-4" aria-hidden />
                </span>
                <div className="min-w-0 flex-1">
                  <button type="button" onClick={() => void withFreshLinks(doc, setViewing)}
                    className="block max-w-full truncate rounded text-right text-sm font-medium text-gray-900 hover:text-blue-600 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:text-white">
                    {name}
                  </button>
                  <div className="text-xs text-gray-500 dark:text-gray-400">{uploadedLabel(doc)}</div>
                </div>
                <div className="flex flex-shrink-0 items-center">
                  <button type="button" className={ICON} title="צפייה" aria-label={`צפייה ב${name}`} onClick={() => void withFreshLinks(doc, setViewing)}><Eye className="h-4 w-4" /></button>
                  <button type="button" className={ICON} title="הורדה" aria-label={`הורדת ${name}`} onClick={() => void download(doc)}><Download className="h-4 w-4" /></button>
                  {canChange && (
                    <button type="button" className={cn(ICON, 'hover:text-red-600')} title="מחיקה" aria-label={`מחיקת ${name}`} disabled={busy} onClick={() => setDeleting(doc)}><Trash2 className="h-4 w-4" /></button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}

      <DocumentViewerModal isOpen={viewing !== null} onClose={() => setViewing(null)}
        document={viewing && { file_path: viewing.preview_url, description: viewing.file_name }} />
      <ConfirmationModal isOpen={deleting !== null} onClose={() => setDeleting(null)} variant="danger" loading={busy}
        title="מחיקת מסמך" confirmText="מחיקה"
        message={`המסמך "${deleting ? nameOf(deleting) : ''}" יימחק לצמיתות ולא יהיה אפשר לשחזר אותו. למחוק?`}
        onConfirm={() => deleting && void run(() => source.remove(deleting.id), 'מחיקת המסמך נכשלה')} />
    </section>
  )
})

export default EntityDocuments
