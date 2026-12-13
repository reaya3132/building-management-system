import { useEffect, useMemo, useState } from 'react'
import { FolderOpen } from 'lucide-react'
import CollectionModal, { ErrorBanner, Field, PrimaryButton, SecondaryButton } from '../collection/CollectionModal'
import { FIELD_CLASS } from '../collection/collectionUtils'
import SearchableMultiSelect, { type ComboOption } from '../task-management/SearchableMultiSelect'
import {
  reportFoldersApi,
  reportsErrorMessage,
  type FolderBuilding,
  type FolderTypeOption,
  type ReportFolder,
} from '../../lib/periodicReportsApi'

interface Props {
  isOpen: boolean
  projectId: number
  /** null = create a new folder. */
  folder: ReportFolder | null
  onClose: () => void
  onSaved: (folder: ReportFolder) => void
}

/**
 * Create or edit a report folder. On create the user picks the folder type; its name fills
 * the folder name until the user types their own (the name stays a separate field). The type
 * is fixed after creation. Buildings come from the project; the server validates everything.
 */
export default function FolderModal({ isOpen, projectId, folder, onClose, onSaved }: Props) {
  const [types, setTypes] = useState<FolderTypeOption[]>([])
  const [buildings, setBuildings] = useState<FolderBuilding[]>([])
  const [typeId, setTypeId] = useState<number | ''>('')
  const [name, setName] = useState('')
  const [nameEdited, setNameEdited] = useState(false)
  const [buildingIds, setBuildingIds] = useState<number[]>([])
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!isOpen) return
    setError(null)
    setTypeId(folder?.folder_type.id ?? '')
    setName(folder?.name ?? '')
    setNameEdited(Boolean(folder))
    setBuildingIds(folder?.buildings.map((b) => b.id) ?? [])
    setLoading(true)
    Promise.all([
      folder ? Promise.resolve<FolderTypeOption[]>([]) : reportFoldersApi.folderTypes(projectId),
      reportFoldersApi.buildings(projectId),
    ])
      .then(([t, b]) => { setTypes(t); setBuildings(b) })
      .catch((err) => setError(reportsErrorMessage(err, 'טעינת הנתונים לטופס נכשלה')))
      .finally(() => setLoading(false))
  }, [isOpen, folder, projectId])

  const options = useMemo<ComboOption[]>(() => buildings.map((b) => ({ id: b.id, label: b.name })), [buildings])

  const pickType = (value: string) => {
    const id = value ? Number(value) : ''
    setTypeId(id)
    if (!nameEdited) setName(types.find((t) => t.id === id)?.name ?? '')
  }

  const canSave = !saving && !loading && (folder !== null || typeId !== '') && (folder === null || name.trim() !== '')

  const submit = async () => {
    setSaving(true)
    setError(null)
    try {
      const saved = folder
        ? await reportFoldersApi.update(projectId, folder.id, { name: name.trim(), building_ids: buildingIds })
        : await reportFoldersApi.create(projectId, {
          folder_type_item_id: Number(typeId), name: name.trim() || null, building_ids: buildingIds,
        })
      onSaved(saved)
    } catch (err) {
      setError(reportsErrorMessage(err, folder ? 'שמירת התיקייה נכשלה' : 'יצירת התיקייה נכשלה'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <CollectionModal
      isOpen={isOpen}
      onClose={onClose}
      icon={FolderOpen}
      title={folder ? 'עריכת תיקייה' : 'תיקייה חדשה'}
      subtitle={folder ? `סוג: ${folder.folder_type.name}` : undefined}
      closeOnBackdropClick={false}
      footer={(
        <>
          <PrimaryButton onClick={submit} disabled={!canSave}>{saving ? 'שומר…' : folder ? 'שמירה' : 'יצירה'}</PrimaryButton>
          <SecondaryButton onClick={onClose} disabled={saving}>ביטול</SecondaryButton>
        </>
      )}
    >
      <form onSubmit={(e) => { e.preventDefault(); if (canSave) submit() }} className="flex flex-col gap-4">
        <ErrorBanner message={error} />
        {!folder && (
          <Field label="סוג תיקייה" required>
            <select className={FIELD_CLASS} value={typeId} onChange={(e) => pickType(e.target.value)} disabled={loading} autoFocus>
              <option value="">{loading ? 'טוען…' : 'בחירת סוג תיקייה'}</option>
              {types.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
            {!loading && types.length === 0 && (
              <span className="mt-1 block text-xs text-gray-500">אין סוגי תיקיות פעילים בצ׳קליסט.</span>
            )}
          </Field>
        )}
        <Field label="שם התיקייה" required={Boolean(folder)}>
          <input className={FIELD_CLASS} value={name} maxLength={255}
            onChange={(e) => { setName(e.target.value); setNameEdited(true) }}
            placeholder={folder ? undefined : 'יתמלא לפי סוג התיקייה'} />
        </Field>
        <SearchableMultiSelect
          label="בניינים"
          options={options}
          selectedIds={buildingIds}
          onChange={setBuildingIds}
          placeholder={loading ? 'טוען…' : 'בחירת בניינים (אופציונלי)'}
          emptyText="אין בניינים בפרויקט"
        />
        {folder && buildingIds.length < folder.buildings.length && (
          <p className="text-xs text-gray-500 dark:text-gray-400">
            הסרת בניין מוחקת רק את השיוך לתיקייה. דוחות קיימים של הבניין נשארים.
          </p>
        )}
        <button type="submit" hidden aria-hidden />
      </form>
    </CollectionModal>
  )
}
