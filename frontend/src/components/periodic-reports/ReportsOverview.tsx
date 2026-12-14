import { useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, FileText, History, Search, X } from 'lucide-react'
import { cn } from '../../lib/utils'
import {
  BUCKET_LABELS,
  daysLabel,
  formatDate,
  overviewApi,
  periodicityLabel,
  reportFoldersApi,
  reportsErrorMessage,
  type NamedRef,
  type OverviewPage,
  type OverviewQuery,
  type OverviewRow,
  type ReportFolder,
  type ValidityBucket,
} from '../../lib/periodicReportsApi'
import { Alert, CyclesButton, EmptyState, MissingDocumentIcon, ReportPlace, RowSkeleton, StateBadge, TD, TH } from './reportUi'

export const PAGE_SIZE = 25

/** The status row above the table, in the approved mockup's order ("all" first). */
const SEGMENTS: ValidityBucket[] = ['expired', 'due_soon', 'preparation', 'valid']

const BUCKET_STYLES: Record<ValidityBucket, { dot: string; badge: string; days: string; row: string }> = {
  expired: {
    dot: 'bg-red-500',
    badge: 'bg-red-50 text-red-700 ring-red-200 dark:bg-red-950/40 dark:text-red-300 dark:ring-red-900',
    days: 'text-red-600 dark:text-red-400',
    row: 'bg-red-50/70 hover:bg-red-100/70 dark:bg-red-950/20 dark:hover:bg-red-950/40',
  },
  due_soon: {
    dot: 'bg-amber-400',
    badge: 'bg-amber-50 text-amber-800 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-900',
    days: 'text-amber-700 dark:text-amber-400',
    row: 'bg-amber-50/70 hover:bg-amber-100/70 dark:bg-amber-950/20 dark:hover:bg-amber-950/40',
  },
  valid: {
    dot: 'bg-emerald-500',
    badge: 'bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900',
    days: 'text-gray-500 dark:text-gray-400',
    row: '',
  },
  preparation: {
    dot: 'bg-gray-400',
    badge: 'bg-gray-100 text-gray-600 ring-gray-200 dark:bg-gray-700 dark:text-gray-300 dark:ring-gray-600',
    days: 'text-gray-500',
    row: '',
  },
  no_end_date: {
    dot: 'bg-gray-300',
    badge: 'bg-gray-100 text-gray-600 ring-gray-200 dark:bg-gray-700 dark:text-gray-300 dark:ring-gray-600',
    days: 'text-gray-500',
    row: '',
  },
}

const RANGES: { value: string; label: string; days: number | null }[] = [
  { value: '', label: 'תוקף: הכל', days: null },
  { value: '30', label: '30 הימים הקרובים', days: 30 },
  { value: '90', label: '90 הימים הקרובים', days: 90 },
]

const FIELD = 'h-10 rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-900 px-3 text-sm ' +
  'text-gray-800 dark:text-gray-100 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20'

function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** "range" filter → end_from / end_to (today .. today + N days). */
export function rangeQuery(range: string): Pick<OverviewQuery, 'end_from' | 'end_to'> {
  const days = RANGES.find((r) => r.value === range)?.days
  if (!days) return {}
  const today = new Date()
  const to = new Date(today)
  to.setDate(to.getDate() + days)
  return { end_from: isoDay(today), end_to: isoDay(to) }
}

export interface OverviewFilters {
  project?: number
  folder?: number
  building?: number
  type?: number
  bucket?: ValidityBucket
  range?: string
  q?: string
  sort?: 'end_date' | '-end_date'
  page?: number
}

interface Props {
  filters: OverviewFilters
  onFiltersChange: (next: OverviewFilters) => void
  /** Inside a project page: the project is fixed, folders are tabs outside, buildings are a filter. */
  fixedProjectId?: number
  /** Choices for the project filter (all-reports view only). */
  projects?: NamedRef[]
  refreshKey: number
  onOpenReport: (row: OverviewRow) => void
  onOpenCycles: (row: OverviewRow) => void
}

/**
 * The reports table of section 9.6: a filter bar, a status row (also the status filter) with
 * counts, the table sorted by end date with expired and scheduled rows tinted, and paging.
 * Every filter lives in the caller's URL; the server does the filtering, counting and paging.
 */
export default function ReportsOverview({ filters, onFiltersChange, fixedProjectId, projects, refreshKey, onOpenReport, onOpenCycles }: Props) {
  const [data, setData] = useState<OverviewPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [search, setSearch] = useState(filters.q ?? '')
  const [folders, setFolders] = useState<ReportFolder[]>([])

  const projectId = fixedProjectId ?? filters.project
  const query = useMemo<OverviewQuery>(() => ({
    project_id: projectId,
    folder_id: filters.folder,
    building_id: filters.building,
    report_type_item_id: filters.type,
    bucket: filters.bucket,
    q: filters.q || undefined,
    sort: filters.sort ?? 'end_date',
    page: filters.page ?? 1,
    page_size: PAGE_SIZE,
    ...rangeQuery(filters.range ?? ''),
  }), [projectId, filters])

  useEffect(() => {
    let alive = true
    setLoading(true)
    overviewApi.reports(query)
      .then((page) => { if (alive) { setData(page); setError(null) } })
      .catch((err) => { if (alive) setError(reportsErrorMessage(err, 'טעינת הדוחות נכשלה')) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [query, refreshKey])

  // All-reports view: the folder filter lists the folders of the chosen project only.
  const folderChoicesFor = fixedProjectId ? undefined : filters.project
  useEffect(() => {
    if (!folderChoicesFor) { setFolders([]); return }
    reportFoldersApi.list(folderChoicesFor, false).then(setFolders).catch(() => setFolders([]))
  }, [folderChoicesFor])

  // Free-text search is sent after a short pause, not on every key.
  useEffect(() => {
    if ((filters.q ?? '') === search) return
    const t = setTimeout(() => onFiltersChange({ ...filters, q: search || undefined, page: undefined }), 350)
    return () => clearTimeout(t)
  }, [search]) // eslint-disable-line react-hooks/exhaustive-deps

  const set = (patch: Partial<OverviewFilters>) => onFiltersChange({ ...filters, ...patch, page: patch.page })

  const chips: { key: keyof OverviewFilters; label: string }[] = []
  if (!fixedProjectId && filters.project) {
    chips.push({ key: 'project', label: projects?.find((p) => p.id === filters.project)?.name ?? 'פרויקט' })
  }
  if (!fixedProjectId && filters.folder) chips.push({ key: 'folder', label: folders.find((f) => f.id === filters.folder)?.name ?? 'תיקייה' })
  if (filters.building) chips.push({ key: 'building', label: data?.buildings.find((b) => b.id === filters.building)?.name ?? 'בניין' })
  if (filters.type) chips.push({ key: 'type', label: data?.report_types.find((t) => t.id === filters.type)?.name ?? 'סוג דוח' })
  if (filters.range) chips.push({ key: 'range', label: RANGES.find((r) => r.value === filters.range)?.label ?? '' })
  if (filters.q) chips.push({ key: 'q', label: `"${filters.q}"` })

  const clearAll = () => {
    setSearch('')
    onFiltersChange({ folder: fixedProjectId ? filters.folder : undefined, sort: filters.sort })
  }
  const filtered = chips.length > 0 || Boolean(filters.bucket)

  const total = data?.total ?? 0
  const page = filters.page ?? 1
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const columns = 7
  const sortDesc = filters.sort === '-end_date'
  const allCount = data ? Object.values(data.counts).reduce((a, b) => a + b, 0) : null

  return (
    <section className="overflow-hidden rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
      <div className="flex flex-wrap items-center gap-2 border-b border-gray-100 dark:border-gray-700 p-3">
        <label className="relative min-w-[14rem] flex-1">
          <span className="sr-only">חיפוש דוחות</span>
          <Search className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input value={search} onChange={(e) => setSearch(e.target.value)}
            placeholder={fixedProjectId ? 'חיפוש בפרויקט' : 'חיפוש לפי שם דוח, בניין או תיקייה'}
            className={cn(FIELD, 'w-full pr-9')} />
        </label>
        {!fixedProjectId && projects && (
          <select aria-label="פרויקט" className={FIELD} value={filters.project ?? ''}
            onChange={(e) => set({ project: Number(e.target.value) || undefined, folder: undefined, building: undefined })}>
            <option value="">כל הפרויקטים</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        {fixedProjectId && (
          <select aria-label="בניין" className={FIELD} value={filters.building ?? ''}
            onChange={(e) => set({ building: Number(e.target.value) || undefined })}>
            <option value="">כל הבניינים</option>
            {(data?.buildings ?? []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        )}
        <select aria-label="סוג דוח" className={FIELD} value={filters.type ?? ''}
          onChange={(e) => set({ type: Number(e.target.value) || undefined })}>
          <option value="">כל סוגי הדוחות</option>
          {(data?.report_types ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        {!fixedProjectId && (
          <select aria-label="תיקייה" className={FIELD} value={filters.folder ?? ''} disabled={!filters.project}
            title={filters.project ? undefined : 'בחרו פרויקט כדי לסנן לפי תיקייה'}
            onChange={(e) => set({ folder: Number(e.target.value) || undefined })}>
            <option value="">כל התיקיות</option>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
        )}
        <select aria-label="טווח תוקף" className={FIELD} value={filters.range ?? ''}
          onChange={(e) => set({ range: e.target.value || undefined })}>
          {RANGES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select>
      </div>

      <div role="group" aria-label="סינון לפי מצב" className="flex flex-wrap items-center gap-0.5 border-b border-gray-100 dark:border-gray-700 px-2.5 py-2">
        {([undefined, ...SEGMENTS] as (ValidityBucket | undefined)[]).map((b) => {
          const on = filters.bucket === b
          const count = b ? data?.counts[b] : allCount
          return (
            <button key={b ?? 'all'} type="button" aria-pressed={on} onClick={() => set({ bucket: b })}
              className={cn('inline-flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] font-semibold transition',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40',
                on ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300'
                  : 'text-gray-500 hover:bg-gray-100 hover:text-gray-800 dark:text-gray-400 dark:hover:bg-gray-700')}>
              {b && <span className={cn('h-2 w-2 rounded-full', BUCKET_STYLES[b].dot)} aria-hidden />}
              {b ? BUCKET_LABELS[b] : 'הכל'}
              <span className="font-medium tabular-nums opacity-80">{count ?? '—'}</span>
            </button>
          )
        })}
        {filtered && (
          <button type="button" onClick={clearAll} className="ms-auto px-1 py-1.5 text-[13px] text-gray-500 hover:text-gray-800">ניקוי סינון</button>
        )}
      </div>

      {chips.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-b border-gray-100 dark:border-gray-700 px-3 py-2">
          {chips.map((c) => (
            <button key={c.key} type="button" onClick={() => { if (c.key === 'q') setSearch(''); set({ [c.key]: undefined }) }}
              className="inline-flex items-center gap-1 rounded-full bg-blue-50 dark:bg-blue-950/40 px-2.5 py-1 text-xs font-medium text-blue-700 dark:text-blue-300 hover:bg-blue-100"
              aria-label={`הסרת הסינון ${c.label}`}>
              {c.label}<X className="h-3 w-3" aria-hidden />
            </button>
          ))}
        </div>
      )}

      <Alert message={error} />

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-900/40 text-gray-500 dark:text-gray-400">
            <tr>
              <th className={TH}>שם הדוח</th>
              <th className={TH}>{fixedProjectId ? 'בניין' : 'פרויקט · בניין'}</th>
              <th className={TH}>תיקייה</th>
              <th className={TH}>מצב</th>
              <th className={TH}>תאריך התחלה</th>
              <th className={TH} aria-sort={sortDesc ? 'descending' : 'ascending'}>
                <button type="button" onClick={() => set({ sort: sortDesc ? undefined : '-end_date' })}
                  className="inline-flex items-center gap-1 font-medium text-gray-700 dark:text-gray-200 hover:text-blue-600">
                  תאריך סיום {sortDesc ? <ArrowDown className="h-3.5 w-3.5" /> : <ArrowUp className="h-3.5 w-3.5" />}
                </button>
              </th>
              <th className={TH} title="מחזורים">
                <History className="inline h-4 w-4" aria-hidden /><span className="sr-only">מחזורים</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {loading && !data && <RowSkeleton columns={columns} rows={5} />}
            {data?.items.map((r) => {
              const tint = r.bucket && !r.tracking_stopped ? BUCKET_STYLES[r.bucket].row : ''
              return (
                <tr key={r.id} tabIndex={0} onClick={() => onOpenReport(r)}
                  onKeyDown={(e) => { if (e.key === 'Enter') onOpenReport(r) }}
                  className={cn('cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-blue-500/40',
                    tint || 'hover:bg-blue-50/40 dark:hover:bg-gray-700/40')}>
                  <td className={TD}>
                    <div className="flex items-center gap-3">
                      <span className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-gray-100 dark:bg-gray-700 text-gray-500">
                        <FileText className="h-4 w-4" aria-hidden />
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate font-semibold text-gray-900 dark:text-white">{r.name}</span>
                          {r.missing_document && <MissingDocumentIcon />}
                        </div>
                        <div className="truncate text-xs text-gray-500">
                          {r.periodicity_value && r.periodicity_unit
                            ? periodicityLabel({ value: r.periodicity_value, unit: r.periodicity_unit })
                            : 'תדירות לא הוגדרה'}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td className={TD}><ReportPlace project={fixedProjectId ? undefined : r.project.name} building={r.building?.name ?? null} /></td>
                  <td className={cn(TD, 'text-gray-600 dark:text-gray-300')}>{r.folder.name}</td>
                  <td className={TD}><RowStatus row={r} /></td>
                  <td className={cn(TD, 'whitespace-nowrap tabular-nums text-gray-600 dark:text-gray-300')}>
                    {r.cycle_start_date ? formatDate(r.cycle_start_date) : <span className="text-gray-400">—</span>}
                  </td>
                  <td className={cn(TD, 'whitespace-nowrap')}>
                    {r.cycle_end_date ? (
                      <>
                        <div className="font-semibold tabular-nums text-gray-900 dark:text-white">{formatDate(r.cycle_end_date)}</div>
                        <div className={cn('text-xs', r.bucket ? BUCKET_STYLES[r.bucket].days : 'text-gray-500')}>{daysLabel(r.days_to_end)}</div>
                      </>
                    ) : <span className="text-gray-400">—</span>}
                  </td>
                  <td className={TD}><CyclesButton count={r.cycle_count} missingPast={r.past_cycles_missing_documents} reportName={r.name} onClick={() => onOpenCycles(r)} /></td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {data && data.items.length === 0 && (
        <div className="p-6">
          <EmptyState icon={<FileText className="h-6 w-6" />} title={filtered ? 'לא נמצאו דוחות מתאימים' : 'אין עדיין דוחות'}
            hint={filtered ? 'נסו לשנות או לנקות את הסינון.' : 'דוחות נוצרים מתוך תיקייה בעמוד הפרויקט.'}
            action={filtered ? <button type="button" onClick={clearAll} className="text-sm text-blue-600 underline">ניקוי הסינון</button> : undefined} />
        </div>
      )}

      {total > 0 && (
        <div className="flex items-center justify-between gap-3 border-t border-gray-100 dark:border-gray-700 px-4 py-3 text-sm text-gray-500">
          <span>מציג {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} מתוך {total} דוחות</span>
          {pages > 1 && (
            <nav aria-label="עמודים" className="flex items-center gap-1">
              <button type="button" aria-label="העמוד הקודם" disabled={page <= 1} onClick={() => set({ page: page - 1 })}
                className="flex h-8 w-8 items-center justify-center rounded-lg border border-gray-200 dark:border-gray-600 disabled:opacity-40"><ChevronRight className="h-4 w-4" /></button>
              <span className="px-2 text-gray-700 dark:text-gray-200">{page} / {pages}</span>
              <button type="button" aria-label="העמוד הבא" disabled={page >= pages} onClick={() => set({ page: page + 1 })}
                className="flex h-8 w-8 items-center justify-center rounded-lg border border-gray-200 dark:border-gray-600 disabled:opacity-40"><ChevronLeft className="h-4 w-4" /></button>
            </nav>
          )}
        </div>
      )}
    </section>
  )
}

/** Validity bucket as the status; lifecycle badge for inactive reports. */
function RowStatus({ row }: { row: OverviewRow }) {
  if (row.lifecycle_state === 'archived' || row.lifecycle_state === 'inactive') return <StateBadge state={row.lifecycle_state} />
  if (!row.bucket) return <span className="text-gray-400">—</span>
  const label = row.tracking_stopped ? 'המעקב הופסק' : BUCKET_LABELS[row.bucket]
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap', BUCKET_STYLES[row.bucket].badge)}>
      <span className={cn('h-1.5 w-1.5 rounded-full', BUCKET_STYLES[row.bucket].dot)} aria-hidden />
      {label}
    </span>
  )
}
