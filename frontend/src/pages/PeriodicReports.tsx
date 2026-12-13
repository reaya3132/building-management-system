import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { FileText, FolderTree, Lock, Search } from 'lucide-react'
import api from '../lib/api'
import { cn } from '../lib/utils'
import {
  reportFoldersApi,
  reportsErrorMessage,
  useReportsAccess,
  type ReportProject,
} from '../lib/periodicReportsApi'
import type { UserForTask } from './TaskCalendar'
import { Alert, EmptyState } from '../components/periodic-reports/reportUi'
import FolderList from '../components/periodic-reports/FolderList'
import FolderReports from '../components/periodic-reports/FolderReports'
import ReportPanel from '../components/periodic-reports/ReportPanel'

/**
 * The reports module (דוחות): its own Sidebar module, organized by parent projects.
 * Project -> folders -> reports, with the report in a side panel. The selection lives in
 * the URL (?project=&folder=&report=), so a view can be linked to and Back works.
 */
export default function PeriodicReports() {
  const access = useReportsAccess()
  const [params, setParams] = useSearchParams()
  const projectId = Number(params.get('project')) || null
  const folderId = Number(params.get('folder')) || null
  const reportId = Number(params.get('report')) || null

  const [projects, setProjects] = useState<ReportProject[]>([])
  const [showArchived, setShowArchived] = useState(false)
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [users, setUsers] = useState<UserForTask[]>([])
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    setLoading(true)
    reportFoldersApi.projects(showArchived)
      .then((list) => { setProjects(list); setError(null) })
      .catch((err) => setError(reportsErrorMessage(err, 'טעינת הפרויקטים נכשלה')))
      .finally(() => setLoading(false))
  }, [showArchived])

  const project = projects.find((p) => p.id === projectId) ?? null
  const canManage = project ? access.canManage(project.id) : false

  useEffect(() => {
    if (!canManage || users.length > 0) return
    api.get<UserForTask[]>('/users/for-tasks').then((r) => setUsers(r.data)).catch(() => setUsers([]))
  }, [canManage, users.length])

  const navigate = useCallback((next: { project?: number | null; folder?: number | null; report?: number | null }) => {
    const p = new URLSearchParams()
    const values = { project: projectId, folder: folderId, report: reportId, ...next }
    Object.entries(values).forEach(([k, v]) => { if (v) p.set(k, String(v)) })
    setParams(p)
  }, [projectId, folderId, reportId, setParams])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    return q ? projects.filter((p) => p.name.toLowerCase().includes(q)) : projects
  }, [projects, query])

  return (
    <div dir="rtl" className="space-y-6">
      <header className="flex items-center gap-3">
        <div className="w-11 h-11 rounded-xl bg-gray-100 dark:bg-gray-800 flex items-center justify-center">
          <FileText className="w-6 h-6 text-gray-700 dark:text-gray-200" />
        </div>
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">דוחות</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">דוחות תקופתיים לפי פרויקט ותיקייה</p>
        </div>
      </header>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <nav aria-label="פרויקטים" className="rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm lg:self-start lg:sticky lg:top-4">
          <div className="border-b border-gray-100 dark:border-gray-700 p-3 space-y-2">
            <label className="relative block">
              <span className="sr-only">חיפוש פרויקט</span>
              <Search className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="חיפוש פרויקט"
                className="w-full rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-900 py-2 pr-9 pl-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20" />
            </label>
            <label className="flex items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-gray-300 text-blue-600" />
              הצגת פרויקטים בארכיון
            </label>
          </div>
          <ul className="max-h-[60vh] overflow-y-auto p-1.5 lg:max-h-[calc(100vh-14rem)]">
            {loading && projects.length === 0 && [0, 1, 2, 3].map((i) => (
              <li key={i} className="m-1.5 h-9 rounded-lg bg-gray-100 dark:bg-gray-700 animate-pulse" />
            ))}
            {!loading && shown.length === 0 && (
              <li className="px-3 py-6 text-center text-sm text-gray-500 dark:text-gray-400">{query ? 'לא נמצאו פרויקטים' : 'אין פרויקטים ראשיים'}</li>
            )}
            {shown.map((p) => {
              const allowed = access.canView(p.id)
              const selected = p.id === projectId
              return (
                <li key={p.id}>
                  <button type="button" disabled={!allowed} aria-current={selected ? 'page' : undefined}
                    title={allowed ? undefined : 'אין לך הרשאה לדוחות של פרויקט זה'}
                    onClick={() => navigate({ project: p.id, folder: null, report: null })}
                    className={cn('flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-right text-sm transition',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40',
                      selected ? 'bg-blue-50 font-semibold text-blue-800 dark:bg-blue-950/40 dark:text-blue-200'
                        : allowed ? 'text-gray-800 hover:bg-gray-50 dark:text-gray-200 dark:hover:bg-gray-700/50'
                          : 'cursor-not-allowed text-gray-400 dark:text-gray-500')}>
                    <span className="truncate">{p.name}</span>
                    <span className="flex flex-shrink-0 items-center gap-1">
                      {!p.is_active && <span className="rounded bg-gray-100 dark:bg-gray-700 px-1.5 text-[11px] text-gray-500">ארכיון</span>}
                      {!allowed && <Lock className="h-3.5 w-3.5" aria-hidden />}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </nav>

        <main className="min-w-0">
          <Alert message={error} />
          {!project ? (
            <EmptyState icon={<FolderTree className="h-6 w-6" />}
              title={projectId && !loading ? 'הפרויקט לא נמצא' : 'בחרו פרויקט'}
              hint="בחרו פרויקט ראשי מהרשימה כדי לראות את תיקיות הדוחות שלו." />
          ) : folderId ? (
            <FolderReports key={folderId} project={project} folderId={folderId} canManage={canManage} refreshKey={refreshKey}
              onBack={() => navigate({ folder: null, report: null })} onOpenReport={(id) => navigate({ report: id })} />
          ) : (
            <FolderList key={project.id} project={project} canManage={canManage} onOpen={(id) => navigate({ folder: id, report: null })} />
          )}
        </main>
      </div>

      {project && reportId && (
        <ReportPanel key={reportId} projectId={project.id} reportId={reportId} canManage={canManage} users={users}
          onClose={() => navigate({ report: null })} onChanged={() => setRefreshKey((k) => k + 1)} />
      )}
    </div>
  )
}
