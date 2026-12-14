import { useCallback, useEffect, useState } from 'react'
import { Archive, ArchiveRestore, ChevronRight, FilePlus2, FileText, Lock, Pencil } from 'lucide-react'
import ConfirmationModal from '../ConfirmationModal'
import {
  formatDate,
  periodicityLabel,
  periodicReportsApi,
  reportFoldersApi,
  reportState,
  reportsErrorMessage,
  type PeriodicReport,
  type ReportFolder,
  type ReportProject,
} from '../../lib/periodicReportsApi'
import { Alert, BuildingsLine, CyclesButton, EmptyState, MissingDocumentIcon, PRIMARY_BUTTON, ReportPlace, RowSkeleton, Segmented, StateBadge, TD, TEXT_BUTTON, TH, Validity } from './reportUi'
import AddReportsModal from './AddReportsModal'
import FolderModal from './FolderModal'

interface Props {
  project: ReportProject
  folderId: number
  canManage: boolean
  /** Bumped by the page when a report changed on its page. */
  refreshKey: number
  onBack: () => void
  onOpenReport: (reportId: number) => void
  onOpenCycles: (reportId: number) => void
}

/**
 * One folder: its name with the buildings under it, its reports (active or archived) and
 * the actions on the folder. An archived folder is view only, its reports included.
 */
export default function FolderReports({ project, folderId, canManage, refreshKey, onBack, onOpenReport, onOpenCycles }: Props) {
  const [folder, setFolder] = useState<ReportFolder | null>(null)
  const [reports, setReports] = useState<PeriodicReport[]>([])
  const [archived, setArchived] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<'edit' | 'add' | 'archive' | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [f, r] = await Promise.all([
        reportFoldersApi.get(project.id, folderId),
        periodicReportsApi.list(project.id, folderId, archived),
      ])
      setFolder(f)
      setReports(r)
      setError(null)
    } catch (err) {
      setError(reportsErrorMessage(err, 'טעינת התיקייה נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [project.id, folderId, archived])

  useEffect(() => { load() }, [load, refreshKey])

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    setBusy(true)
    setError(null)
    try {
      await action()
      await load()
    } catch (err) {
      setError(reportsErrorMessage(err, fallback))
    } finally {
      setBusy(false)
      setDialog(null)
    }
  }

  const manage = canManage && folder !== null && !folder.is_archived

  return (
    <div className="space-y-4">
      <button type="button" onClick={onBack}
        className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white">
        <ChevronRight className="h-4 w-4" />{project.name}
      </button>

      {folder === null ? (
        loading ? <div className="h-16 rounded-xl bg-gray-100 dark:bg-gray-700 animate-pulse" /> : <Alert message={error} />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-xl font-bold text-gray-900 dark:text-white">{folder.name}</h2>
              <BuildingsLine names={folder.buildings.map((b) => b.name)} className="text-sm" />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">סוג תיקייה: {folder.folder_type.name}</p>
            </div>
            {canManage && (
              <div className="flex flex-wrap gap-2">
                {folder.is_archived ? (
                  <button type="button" className={TEXT_BUTTON} disabled={busy}
                    onClick={() => run(() => reportFoldersApi.restore(project.id, folder.id), 'שחזור התיקייה נכשל')}>
                    <ArchiveRestore className="h-4 w-4" />שחזור תיקייה
                  </button>
                ) : (
                  <>
                    <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('edit')}>
                      <Pencil className="h-4 w-4" />עריכה
                    </button>
                    <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('archive')}>
                      <Archive className="h-4 w-4" />העברה לארכיון
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          {folder.is_archived && (
            <div className="flex items-center gap-2 rounded-lg bg-gray-100 dark:bg-gray-700/60 px-3 py-2 text-sm text-gray-700 dark:text-gray-200">
              <Lock className="h-4 w-4 flex-shrink-0" />התיקייה בארכיון: התיקייה והדוחות שבה זמינים לצפייה בלבד.
            </div>
          )}
          <Alert message={error} onDismiss={() => setError(null)} />

          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 pb-3 dark:border-gray-700">
            <h3 className="font-semibold text-gray-900 dark:text-white">דוחות</h3>
            <div className="flex items-center gap-2">
              <Segmented label="תצוגת דוחות" value={archived} onChange={setArchived}
                options={[{ value: false, label: 'פעילים' }, { value: true, label: 'ארכיון' }]} />
              {manage && (
                <button type="button" className={PRIMARY_BUTTON} onClick={() => setDialog('add')}>
                  <FilePlus2 className="h-4 w-4" />הוספת דוחות
                </button>
              )}
            </div>
          </div>

          {!loading && reports.length === 0 ? (
            <EmptyState icon={<FileText className="h-6 w-6" />}
              title={archived ? 'אין דוחות בארכיון' : 'אין עדיין דוחות בתיקייה'}
              hint={!archived && manage ? 'הוסיפו דוחות מתוך סוגי הדוחות המשויכים לסוג התיקייה.' : undefined}
              action={!archived && manage && (
                <button type="button" className={PRIMARY_BUTTON} onClick={() => setDialog('add')}><FilePlus2 className="h-4 w-4" />הוספת דוחות</button>
              )} />
          ) : (
            <div className="overflow-x-auto rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
              <table className="w-full text-sm">
                <thead className="bg-gray-50/80 dark:bg-gray-900/40 text-gray-500 dark:text-gray-400">
                  <tr>
                    <th className={TH}>דוח</th>
                    <th className={TH}>בניין</th>
                    <th className={TH}>מצב</th>
                    <th className={TH}>מחזוריות</th>
                    <th className={TH}>תאריך התחלה</th>
                    <th className={TH}>תאריך סיום</th>
                    <th className={TH}>תוקף</th>
                    <th className={TH}>אחראי</th>
                    <th className={TH}>מחזורים</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {loading && reports.length === 0 && <RowSkeleton columns={9} />}
                  {reports.map((r) => (
                    <tr key={r.id} className="cursor-pointer hover:bg-gray-50/80 dark:hover:bg-gray-700/30" onClick={() => onOpenReport(r.id)}>
                      <td className={TD}>
                        <button type="button" className="text-right font-semibold text-gray-900 hover:underline focus-visible:underline focus-visible:outline-none dark:text-white"
                          onClick={(e) => { e.stopPropagation(); onOpenReport(r.id) }}>
                          {r.name}
                        </button>
                        {r.missing_document && <span className="mr-1.5 inline-flex align-middle"><MissingDocumentIcon /></span>}
                      </td>
                      <td className={TD}><ReportPlace building={r.building?.name ?? null} /></td>
                      <td className={TD}><StateBadge state={reportState(r)} /></td>
                      <td className={TD}><span className="text-gray-700 dark:text-gray-300">{periodicityLabel(r.periodicity)}</span></td>
                      <td className={TD}><span className="text-gray-700 dark:text-gray-300">{formatDate(r.current_cycle?.start_date ?? null)}</span></td>
                      <td className={TD}>
                        <span className="text-gray-700 dark:text-gray-300">
                          {r.current_cycle ? (r.current_cycle.end_date ? formatDate(r.current_cycle.end_date) : 'ללא') : '—'}
                        </span>
                      </td>
                      <td className={TD}><Validity color={r.validity_color} withLabel /></td>
                      <td className={TD}><span className="text-gray-700 dark:text-gray-300">{r.primary_assignee?.full_name ?? '—'}</span></td>
                      {/* cycles are numbered from 1 and never deleted, so the current number is the count */}
                      <td className={TD}><CyclesButton count={r.current_cycle?.cycle_no ?? 0} missingPast={r.past_cycles_missing_documents} reportName={r.name} onClick={() => onOpenCycles(r.id)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <FolderModal isOpen={dialog === 'edit'} projectId={project.id} folder={folder} onClose={() => setDialog(null)}
            onSaved={async () => { setDialog(null); await load() }} />
          <AddReportsModal isOpen={dialog === 'add'} projectId={project.id} folderId={folder.id} onClose={() => setDialog(null)} onChanged={load} />
          <ConfirmationModal isOpen={dialog === 'archive'} onClose={() => setDialog(null)} variant="warning" loading={busy}
            title="העברת תיקייה לארכיון" confirmText="העברה לארכיון"
            message="התיקייה והדוחות הפעילים שבה יועברו לארכיון. שחזור התיקייה יחזיר את הדוחות שהועברו יחד איתה."
            onConfirm={() => run(() => reportFoldersApi.archive(project.id, folder.id), 'ההעברה לארכיון נכשלה')} />
        </>
      )}
    </div>
  )
}
