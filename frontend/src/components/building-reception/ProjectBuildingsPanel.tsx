import { useCallback, useEffect, useState } from 'react'
import { Building2, Pencil, Plus, Monitor, MonitorOff } from 'lucide-react'
import type { BuildingCreate, BuildingListItem, BuildingUpdate } from '../../types/api'
import ProjectBuildingsAPI, { buildingErrorMessage } from '../../lib/projectBuildingsApi'
import CreateBuildingModal from './CreateBuildingModal'
import { usePermission } from '../../hooks/usePermission'

interface ProjectBuildingsPanelProps {
  projectId: number
  projectName: string
  /** Archived projects keep editing existing buildings but cannot get new ones. */
  projectActive: boolean
}

/**
 * Building management of a parent project (פרויקט על): every building of the project,
 * shown at the reception desk or not, with create (active projects only), edit and the
 * desk-visibility toggle. Buildings cannot be deleted or moved to another project.
 * Rendered only for users holding the `building` permission.
 */
export default function ProjectBuildingsPanel({ projectId, projectName, projectActive }: ProjectBuildingsPanelProps) {
  const canCreate = usePermission('write', 'building')
  const canEdit = usePermission('update', 'building')
  const [buildings, setBuildings] = useState<BuildingListItem[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<BuildingListItem | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [modalError, setModalError] = useState<string | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setBuildings(await ProjectBuildingsAPI.list(projectId))
      setLoadError(null)
    } catch (error) {
      setLoadError(buildingErrorMessage(error))
    } finally {
      setLoading(false)
    }
  }, [projectId])

  useEffect(() => {
    void load()
  }, [load])

  const openCreate = () => {
    setEditing(null)
    setModalError(null)
    setModalOpen(true)
  }

  const openEdit = (building: BuildingListItem) => {
    setEditing(building)
    setModalError(null)
    setModalOpen(true)
  }

  const save = async (action: () => Promise<unknown>) => {
    setSubmitting(true)
    setModalError(null)
    try {
      await action()
      setModalOpen(false)
      await load()
    } catch (error) {
      setModalError(buildingErrorMessage(error)) // e.g. 409 duplicate name stays in the modal
    } finally {
      setSubmitting(false)
    }
  }

  const handleCreate = (payload: BuildingCreate) => save(() => ProjectBuildingsAPI.create(projectId, payload))
  const handleUpdate = (changes: BuildingUpdate) =>
    editing ? save(() => ProjectBuildingsAPI.update(projectId, editing.id, changes)) : Promise.resolve()

  const toggleDesk = async (building: BuildingListItem) => {
    setRowError(null)
    try {
      await ProjectBuildingsAPI.update(projectId, building.id, { show_in_reception_desk: !building.show_in_reception_desk })
      await load()
    } catch (error) {
      setRowError(buildingErrorMessage(error))
    }
  }

  return (
    <section dir="rtl" className="bg-white dark:bg-gray-800 rounded-2xl shadow-sm border border-gray-200 dark:border-gray-700 p-6">
      <div className="flex items-center justify-between gap-3 mb-4">
        <h2 className="text-lg font-bold text-gray-900 dark:text-white flex items-center gap-2">
          <Building2 className="w-5 h-5 text-indigo-500" />
          בניינים בפרויקט
          <span className="text-sm font-semibold text-gray-400">({buildings.length})</span>
        </h2>
        {projectActive ? (
          canCreate && (
            <button
              type="button"
              onClick={openCreate}
              className="text-sm font-bold text-white px-4 py-2 rounded-xl flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700"
            >
              <Plus className="w-4 h-4" />
              בניין חדש
            </button>
          )
        ) : (
          <span className="text-xs font-semibold text-amber-700 bg-amber-50 dark:bg-amber-900/20 rounded-lg px-3 py-1.5">
            הפרויקט בארכיון — ניתן לערוך בניינים קיימים, אך לא להקים חדשים
          </span>
        )}
      </div>

      {(loadError || rowError) && (
        <p role="alert" className="mb-3 text-sm font-semibold text-red-700 dark:text-red-300 bg-red-50 dark:bg-red-900/20 rounded-xl px-3.5 py-2.5">
          {loadError || rowError}
        </p>
      )}

      {loading ? (
        <div className="text-sm text-gray-400 py-6 text-center">טוען בניינים…</div>
      ) : buildings.length === 0 && !loadError ? (
        <div className="text-sm text-gray-400 py-6 text-center">אין עדיין בניינים בפרויקט זה.</div>
      ) : (
        <ul className="flex flex-col gap-2">
          {buildings.map((building) => (
            <li
              key={building.id}
              className="flex items-center gap-3 border border-gray-200 dark:border-gray-700 rounded-xl px-4 py-3"
            >
              <div className="flex-1 min-w-0">
                <div className="font-bold text-gray-900 dark:text-white truncate">{building.name}</div>
                <div className="text-xs text-gray-500 dark:text-gray-400">
                  {building.apartments_count} דירות
                  {building.compound_name ? ` · ${building.compound_name}` : ''}
                </div>
              </div>
              <button
                type="button"
                onClick={() => void toggleDesk(building)}
                disabled={!canEdit}
                aria-label={`${building.show_in_reception_desk ? 'הסתרה מהדלפק' : 'הצגה בדלפק'}: ${building.name}`}
                title={building.show_in_reception_desk ? 'לחץ כדי להסתיר מהדלפק' : 'לחץ כדי להציג בדלפק'}
                className={`text-xs font-bold px-3 py-1.5 rounded-full flex items-center gap-1.5 border ${
                  building.show_in_reception_desk
                    ? 'text-emerald-700 border-emerald-200 bg-emerald-50 dark:bg-emerald-900/20'
                    : 'text-gray-500 border-gray-200 bg-gray-50 dark:bg-gray-700/40'
                }`}
              >
                {building.show_in_reception_desk ? <Monitor className="w-3.5 h-3.5" /> : <MonitorOff className="w-3.5 h-3.5" />}
                {building.show_in_reception_desk ? 'מוצג בדלפק' : 'לא מוצג בדלפק'}
              </button>
              {canEdit && (
                <button
                  type="button"
                  onClick={() => openEdit(building)}
                  aria-label={`עריכת הבניין ${building.name}`}
                  className="w-8 h-8 rounded-lg flex items-center justify-center text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/20"
                >
                  <Pencil className="w-4 h-4" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      <CreateBuildingModal
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        projectName={projectName}
        building={editing}
        onCreate={handleCreate}
        onUpdate={handleUpdate}
        submitting={submitting}
        error={modalError}
      />
    </section>
  )
}
