import { useEffect, useMemo, useState } from 'react'
import { Building2, Search } from 'lucide-react'
import { cn } from '../../lib/utils'
import {
  BUCKET_LABELS,
  overviewApi,
  reportsErrorMessage,
  type ProjectSummary,
  type ValidityBucket,
} from '../../lib/periodicReportsApi'
import { Alert, EmptyState } from './reportUi'

const BAR: { bucket: ValidityBucket; color: string }[] = [
  { bucket: 'expired', color: 'bg-red-500' },
  { bucket: 'due_soon', color: 'bg-amber-400' },
  { bucket: 'valid', color: 'bg-emerald-500' },
  { bucket: 'preparation', color: 'bg-gray-400' },
  { bucket: 'no_end_date', color: 'bg-gray-300' },
]

/** "By projects" tab: one card per project the user may view, with its validity split. */
export default function ProjectsGrid({ onOpen }: { onOpen: (project: ProjectSummary) => void }) {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null)
  const [showArchived, setShowArchived] = useState(false)
  const [query, setQuery] = useState('')
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    overviewApi.projects(showArchived)
      .then((list) => { setProjects(list); setError(null) })
      .catch((err) => setError(reportsErrorMessage(err, 'טעינת הפרויקטים נכשלה')))
  }, [showArchived])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (projects ?? []).filter((p) => !q || p.name.toLowerCase().includes(q))
  }, [projects, query])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4">
        <label className="relative w-full max-w-xs">
          <span className="sr-only">חיפוש פרויקט</span>
          <Search className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="חיפוש פרויקט"
            className="h-10 w-full rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-900 pr-9 pl-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20" />
        </label>
        <label className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
          <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)}
            className="h-4 w-4 rounded border-gray-300 text-blue-600" />
          הצגת פרויקטים בארכיון
        </label>
      </div>
      <Alert message={error} />
      {projects === null && !error && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map((i) => <div key={i} className="h-36 rounded-2xl bg-gray-100 dark:bg-gray-800 animate-pulse" />)}
        </div>
      )}
      {projects !== null && shown.length === 0 && (
        <EmptyState icon={<Building2 className="h-6 w-6" />} title={query ? 'לא נמצאו פרויקטים' : 'אין פרויקטים להצגה'}
          hint={query ? undefined : 'מוצגים רק פרויקטים ראשיים שיש לך הרשאה לדוחות שלהם.'} />
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((p) => (
          <button key={p.id} type="button" onClick={() => onOpen(p)}
            className="rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-5 text-right shadow-sm transition hover:border-blue-400 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40">
            <div className="flex items-start justify-between gap-2">
              <h3 className="text-base font-semibold text-gray-900 dark:text-white">{p.name}</h3>
              {!p.is_active && <span className="rounded bg-gray-100 dark:bg-gray-700 px-1.5 text-[11px] text-gray-500">ארכיון</span>}
            </div>
            <p className="mt-1 text-sm text-gray-500">{p.folder_count} תיקיות · {p.report_count} דוחות</p>
            <div className="mt-4 flex h-1.5 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-700" aria-hidden>
              {p.report_count > 0 && BAR.map(({ bucket, color }) => p.counts[bucket] > 0 && (
                <div key={bucket} className={color} style={{ width: `${(p.counts[bucket] / p.report_count) * 100}%` }} />
              ))}
            </div>
            <ul className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-gray-500">
              {BAR.filter(({ bucket }) => p.counts[bucket] > 0).map(({ bucket, color }) => (
                <li key={bucket} className="flex items-center gap-1">
                  <span className={cn('h-1.5 w-1.5 rounded-full', color)} aria-hidden />
                  {p.counts[bucket]} {BUCKET_LABELS[bucket]}
                </li>
              ))}
              {p.report_count === 0 && <li>אין דוחות</li>}
            </ul>
          </button>
        ))}
      </div>
    </div>
  )
}
