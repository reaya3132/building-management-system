import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Building2, ChevronLeft, FileText, LayoutList } from 'lucide-react'
import api from '../lib/api'
import { cn } from '../lib/utils'
import {
  reportFoldersApi,
  reportsErrorMessage,
  useReportsAccess,
  type ReportProject,
  type ValidityBucket,
} from '../lib/periodicReportsApi'
import type { UserForTask } from './TaskCalendar'
import { Alert, EmptyState, Segmented, TEXT_BUTTON } from '../components/periodic-reports/reportUi'
import FolderList from '../components/periodic-reports/FolderList'
import FolderReports from '../components/periodic-reports/FolderReports'
import ReportPage from '../components/periodic-reports/ReportPage'
import ProjectsGrid from '../components/periodic-reports/ProjectsGrid'
import ReportsOverview, { type OverviewFilters } from '../components/periodic-reports/ReportsOverview'

/** URL keys of the table filters (shared by the all-reports view and the project page). */
const FILTER_KEYS = ['fp', 'folder', 'building', 'type', 'bucket', 'range', 'q', 'sort', 'page'] as const

function readFilters(params: URLSearchParams): OverviewFilters {
  const num = (k: string) => Number(params.get(k)) || undefined
  return {
    project: num('fp'),
    folder: num('folder'),
    building: num('building'),
    type: num('type'),
    bucket: (params.get('bucket') || undefined) as ValidityBucket | undefined,
    range: params.get('range') || undefined,
    q: params.get('q') || undefined,
    sort: params.get('sort') === '-end_date' ? '-end_date' : undefined,
    page: num('page'),
  }
}

/**
 * The reports module (דוחות), spec section 9.6. Opens on every report the user may view,
 * across projects, sorted by end date ("כל הדוחות"); "לפי פרויקטים" lists project cards.
 * Entering a project shows that project alone (breadcrumbs back): the list of its folders,
 * each opening its reports, or all the project's reports in one table. A report opens as a
 * full page. Everything lives in the URL, so a view can be linked to and Back works.
 */
export default function PeriodicReports() {
  const access = useReportsAccess()
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'projects' ? 'projects' : 'all'
  const projectId = Number(params.get('project')) || null
  const openFolderId = Number(params.get('mfolder')) || null
  const projectView = params.get('pv') === 'reports' ? 'reports' : 'folders'
  const reportId = Number(params.get('report')) || null
  const cyclesParam = params.get('cycles')
  const cyclesView = cyclesParam === 'all' ? 'all' : Number(cyclesParam) || null
  const reportProjectId = Number(params.get('rp')) || projectId
  const filters = useMemo(() => readFilters(params), [params])

  const [projects, setProjects] = useState<ReportProject[]>([])
  const [error, setError] = useState<string | null>(null)
  const [users, setUsers] = useState<UserForTask[]>([])
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    reportFoldersApi.projects(true)
      .then((list) => { setProjects(list); setError(null) })
      .catch((err) => setError(reportsErrorMessage(err, 'טעינת הפרויקטים נכשלה')))
  }, [])

  const project = projects.find((p) => p.id === projectId) ?? null
  const visibleProjects = useMemo(() => projects.filter((p) => access.canView(p.id)), [projects, access])

  const anyManage = reportProjectId ? access.canManage(reportProjectId) : false
  useEffect(() => {
    if (!anyManage || users.length > 0) return
    api.get<UserForTask[]>('/users/for-tasks').then((r) => setUsers(r.data)).catch(() => setUsers([]))
  }, [anyManage, users.length])

  const go = useCallback((next: Record<string, string | number | null | undefined>, keep = true) => {
    const p = keep ? new URLSearchParams(params) : new URLSearchParams()
    Object.entries(next).forEach(([k, v]) => { if (v) p.set(k, String(v)); else p.delete(k) })
    setParams(p)
  }, [params, setParams])

  const setFilters = (f: OverviewFilters) => {
    const next: Record<string, string | number | undefined> = {
      fp: f.project, folder: f.folder, building: f.building, type: f.type, bucket: f.bucket,
      range: f.range, q: f.q, sort: f.sort, page: f.page && f.page > 1 ? f.page : undefined,
    }
    FILTER_KEYS.forEach((k) => { if (!(k in next)) next[k] = undefined })
    go(next)
  }

  const openProject = (id: number) => go({ project: id }, false)
  const home = (tab: 'all' | 'projects') => go({ view: tab === 'projects' ? 'projects' : null }, false)

  if (reportProjectId && reportId) {
    return (
      <ReportPage key={reportId} projectId={reportProjectId} reportId={reportId}
        projectName={projects.find((p) => p.id === reportProjectId)?.name} canManage={access.canManage(reportProjectId)} users={users}
        cyclesView={cyclesView} onCyclesView={(v) => go({ cycles: v })}
        onClose={() => go({ report: null, rp: null, cycles: null })} onOpenProject={() => openProject(reportProjectId)}
        onChanged={() => setRefreshKey((k) => k + 1)} />
    )
  }

  return (
    <div dir="rtl" className="space-y-6">
      {project ? (
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <nav aria-label="ניווט" className="mb-1 flex items-center gap-1 text-sm text-gray-500">
              <button type="button" onClick={() => home('projects')} className="text-blue-600 hover:underline">דוחות</button>
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden />
              {openFolderId
                ? <button type="button" onClick={() => openProject(project.id)} className="text-blue-600 hover:underline">{project.name}</button>
                : <span aria-current="page">{project.name}</span>}
            </nav>
            <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-900 dark:text-white">
              <Building2 className="h-6 w-6 text-gray-500" aria-hidden />{project.name}
              {!project.is_active && <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 text-xs font-normal text-gray-500">ארכיון</span>}
            </h1>
          </div>
          {!openFolderId && (
            <Segmented label="תצוגת הפרויקט" value={projectView}
              onChange={(v) => go({ project: project.id, pv: v === 'reports' ? 'reports' : null }, false)}
              options={[{ value: 'folders', label: 'תיקיות' }, { value: 'reports', label: 'כל דוחות הפרויקט' }]} />
          )}
        </header>
      ) : (
        <header className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gray-100 dark:bg-gray-800">
            <FileText className="h-6 w-6 text-gray-700 dark:text-gray-200" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">דוחות</h1>
            <p className="text-sm text-gray-500 dark:text-gray-400">מעקב אחר תוקף דוחות בכל הפרויקטים</p>
          </div>
        </header>
      )}

      <Alert message={error} />

      {projectId && !project && projects.length > 0 && (
        <EmptyState icon={<Building2 className="h-6 w-6" />} title="הפרויקט לא נמצא"
          action={<button type="button" className={TEXT_BUTTON} onClick={() => home('all')}>חזרה לכל הדוחות</button>} />
      )}

      {!projectId && (
        <>
          <div role="tablist" aria-label="תצוגה" className="flex gap-1 border-b border-gray-200 dark:border-gray-700">
            {([['all', 'כל הדוחות', LayoutList], ['projects', 'לפי פרויקטים', Building2]] as const).map(([key, label, Icon]) => (
              <button key={key} type="button" role="tab" aria-selected={view === key} onClick={() => home(key)}
                className={cn('-mb-px flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition',
                  view === key ? 'border-blue-600 text-blue-700 dark:text-blue-300' : 'border-transparent text-gray-500 hover:text-gray-800')}>
                <Icon className="h-4 w-4" aria-hidden />{label}
              </button>
            ))}
          </div>
          {view === 'all' ? (
            <ReportsOverview filters={filters} onFiltersChange={setFilters} projects={visibleProjects} refreshKey={refreshKey}
              onOpenReport={(r) => go({ report: r.id, rp: r.project.id })}
              onOpenCycles={(r) => go({ report: r.id, rp: r.project.id, cycles: 'all' })} />
          ) : (
            <ProjectsGrid onOpen={(p) => openProject(p.id)} />
          )}
        </>
      )}

      {project && (
        openFolderId ? (
          <FolderReports key={openFolderId} project={project} folderId={openFolderId} canManage={access.canManage(project.id)}
            refreshKey={refreshKey} onBack={() => openProject(project.id)} onOpenReport={(id) => go({ report: id, rp: null })}
            onOpenCycles={(id) => go({ report: id, rp: null, cycles: 'all' })} />
        ) : projectView === 'reports' ? (
          <ReportsOverview key={project.id} filters={filters} onFiltersChange={setFilters} fixedProjectId={project.id}
            refreshKey={refreshKey} onOpenReport={(r) => go({ report: r.id, rp: null })}
            onOpenCycles={(r) => go({ report: r.id, rp: null, cycles: 'all' })} />
        ) : (
          <FolderList key={project.id} project={project} canManage={access.canManage(project.id)} onOpen={(id) => go({ mfolder: id })} />
        )
      )}
    </div>
  )
}
