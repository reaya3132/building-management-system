import { useCallback, useEffect, useState } from 'react'
import { Archive, ArchiveRestore, FolderOpen, FolderPlus, Pencil } from 'lucide-react'
import ConfirmationModal from '../ConfirmationModal'
import {
  formatDateTime,
  reportFoldersApi,
  reportsErrorMessage,
  type ReportFolder,
  type ReportProject,
} from '../../lib/periodicReportsApi'
import { Alert, BuildingsLine, EmptyState, ICON_BUTTON, PRIMARY_BUTTON, RowSkeleton, Segmented, TD, TH } from './reportUi'
import FolderModal from './FolderModal'

interface Props {
  project: ReportProject
  canManage: boolean
  onOpen: (folderId: number) => void
}

/** The folders of a parent project: active or archived, with create / edit / archive / restore. */
export default function FolderList({ project, canManage, onOpen }: Props) {
  const [archived, setArchived] = useState(false)
  const [folders, setFolders] = useState<ReportFolder[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [editing, setEditing] = useState<ReportFolder | 'new' | null>(null)
  const [confirmArchive, setConfirmArchive] = useState<ReportFolder | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setFolders(await reportFoldersApi.list(project.id, archived))
      setError(null)
    } catch (err) {
      setError(reportsErrorMessage(err, 'טעינת התיקיות נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [project.id, archived])

  useEffect(() => { load() }, [load])
  useEffect(() => { setNotice(null) }, [project.id, archived])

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
      setConfirmArchive(null)
    }
  }

  const saved = async (folder: ReportFolder) => {
    setEditing(null)
    setNotice(folder.restored_existing ? 'קיימת כבר תיקייה זהה בארכיון, והיא שוחזרה במקום ליצור חדשה.' : null)
    await load()
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-gray-900 dark:text-white">{project.name}</h2>
          <p className="text-sm text-gray-500 dark:text-gray-400">תיקיות דוחות{!project.is_active && ' · הפרויקט בארכיון'}</p>
        </div>
        <div className="flex items-center gap-2">
          <Segmented label="תצוגת תיקיות" value={archived} onChange={setArchived}
            options={[{ value: false, label: 'פעילות' }, { value: true, label: 'ארכיון' }]} />
          {canManage && project.is_active && (
            <button type="button" className={PRIMARY_BUTTON} onClick={() => setEditing('new')}>
              <FolderPlus className="h-4 w-4" />תיקייה חדשה
            </button>
          )}
        </div>
      </div>

      <Alert message={error} onDismiss={() => setError(null)} />
      {notice && (
        <div role="status" className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-800 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-200">{notice}</div>
      )}

      {!loading && folders.length === 0 ? (
        <EmptyState icon={<FolderOpen className="h-6 w-6" />}
          title={archived ? 'אין תיקיות בארכיון' : 'אין עדיין תיקיות בפרויקט'}
          hint={!archived && canManage ? 'תיקייה מרכזת דוחות מאותו סוג, לבניין אחד או יותר.' : undefined}
          action={!archived && canManage && project.is_active && (
            <button type="button" className={PRIMARY_BUTTON} onClick={() => setEditing('new')}><FolderPlus className="h-4 w-4" />תיקייה חדשה</button>
          )} />
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-gray-50/80 dark:bg-gray-900/40 text-gray-500 dark:text-gray-400">
              <tr>
                <th className={TH}>תיקייה</th>
                <th className={TH}>סוג</th>
                <th className={TH}>{archived ? 'הועברה לארכיון' : 'נוצרה'}</th>
                <th className={TH}><span className="sr-only">פעולות</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {loading && folders.length === 0 && <RowSkeleton columns={4} />}
              {folders.map((f) => (
                <tr key={f.id} className="group cursor-pointer hover:bg-gray-50/80 dark:hover:bg-gray-700/30" onClick={() => onOpen(f.id)}>
                  <td className={TD}>
                    <button type="button" className="text-right font-semibold text-gray-900 hover:underline focus-visible:underline focus-visible:outline-none dark:text-white"
                      onClick={(e) => { e.stopPropagation(); onOpen(f.id) }}>
                      {f.name}
                    </button>
                    <BuildingsLine names={f.buildings.map((b) => b.name)} />
                  </td>
                  <td className={TD}><span className="text-gray-700 dark:text-gray-300">{f.folder_type.name}</span></td>
                  <td className={TD}><span className="text-gray-500 dark:text-gray-400">{formatDateTime(archived ? f.archived_at : f.created_at)}</span></td>
                  <td className={TD + ' whitespace-nowrap text-left'} onClick={(e) => e.stopPropagation()}>
                    {canManage && (
                      <div className="inline-flex items-center gap-0.5 md:opacity-0 md:group-hover:opacity-100 md:focus-within:opacity-100 transition-opacity">
                        {!f.is_archived && (
                          <button type="button" className={ICON_BUTTON} title="עריכה" aria-label={`עריכת ${f.name}`} disabled={busy}
                            onClick={() => setEditing(f)}><Pencil className="h-4 w-4" /></button>
                        )}
                        {f.is_archived ? (
                          <button type="button" className={ICON_BUTTON} title="שחזור" aria-label={`שחזור ${f.name}`} disabled={busy}
                            onClick={() => run(() => reportFoldersApi.restore(project.id, f.id), 'שחזור התיקייה נכשל')}>
                            <ArchiveRestore className="h-4 w-4" />
                          </button>
                        ) : (
                          <button type="button" className={ICON_BUTTON} title="העברה לארכיון" aria-label={`העברת ${f.name} לארכיון`} disabled={busy}
                            onClick={() => setConfirmArchive(f)}><Archive className="h-4 w-4" /></button>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <FolderModal isOpen={editing !== null} projectId={project.id} folder={editing === 'new' ? null : editing}
        onClose={() => setEditing(null)} onSaved={saved} />
      <ConfirmationModal isOpen={confirmArchive !== null} onClose={() => setConfirmArchive(null)} variant="warning" loading={busy}
        title="העברת תיקייה לארכיון" confirmText="העברה לארכיון"
        message={`התיקייה "${confirmArchive?.name ?? ''}" והדוחות הפעילים שבה יועברו לארכיון. שחזור התיקייה יחזיר אותם.`}
        onConfirm={() => confirmArchive && run(() => reportFoldersApi.archive(project.id, confirmArchive.id), 'ההעברה לארכיון נכשלה')} />
    </div>
  )
}
