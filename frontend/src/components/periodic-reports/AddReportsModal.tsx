import { useCallback, useEffect, useMemo, useState } from 'react'
import { ArchiveRestore, FilePlus2 } from 'lucide-react'
import CollectionModal, { ErrorBanner, PrimaryButton, SecondaryButton } from '../collection/CollectionModal'
import { cn } from '../../lib/utils'
import {
  BLOCKED_REASONS,
  periodicReportsApi,
  reportConflicts,
  reportsErrorMessage,
  type ReportConflict,
  type ReportTypeOption,
} from '../../lib/periodicReportsApi'

interface Props {
  isOpen: boolean
  projectId: number
  folderId: number
  onClose: () => void
  /** Called after reports were created or a report was restored. */
  onChanged: () => void
}

/** Selection key per (report type, building); building null = the no-building slot. */
const key = (typeId: number, buildingId: number | null) => `${typeId}:${buildingId ?? '-'}`

/**
 * Add reports to a folder: one list per linked report type with ALL the folder's buildings.
 * A building that already has a report of that type (any state) is disabled up front with the
 * reason; an archived one offers a restore instead. Creation is atomic on the server: a
 * conflict creates nothing, keeps this dialog and the selection, and names the conflicts.
 */
export default function AddReportsModal({ isOpen, projectId, folderId, onClose, onChanged }: Props) {
  const [options, setOptions] = useState<ReportTypeOption[]>([])
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [restoring, setRestoring] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [conflicts, setConflicts] = useState<ReportConflict[]>([])

  const load = useCallback(async (keepSelection: boolean) => {
    setLoading(true)
    try {
      const fresh = await periodicReportsApi.options(projectId, folderId)
      setOptions(fresh)
      const available = new Set(fresh.flatMap((o) => o.buildings.filter((b) => b.available)
        .map((b) => key(o.report_type.id, b.id))))
      setSelected((prev) => keepSelection ? new Set([...prev].filter((k) => available.has(k))) : new Set())
    } catch (err) {
      setError(reportsErrorMessage(err, 'טעינת סוגי הדוחות נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [projectId, folderId])

  useEffect(() => {
    if (!isOpen) return
    setError(null)
    setConflicts([])
    load(false)
  }, [isOpen, load])

  const toggle = (k: string) => setSelected((prev) => {
    const next = new Set(prev)
    if (next.has(k)) next.delete(k)
    else next.add(k)
    return next
  })

  const toggleType = (option: ReportTypeOption, on: boolean) => setSelected((prev) => {
    const next = new Set(prev)
    option.buildings.filter((b) => b.available).forEach((b) => {
      const k = key(option.report_type.id, b.id)
      if (on) next.add(k)
      else next.delete(k)
    })
    return next
  })

  const names = useMemo(() => {
    const types = new Map(options.map((o) => [o.report_type.id, o.report_type.name]))
    const buildings = new Map(options.flatMap((o) => o.buildings).map((b) => [b.id, b.name]))
    return { types, buildings }
  }, [options])

  const submit = async () => {
    const items = options
      .map((o) => ({
        report_type_item_id: o.report_type.id,
        picked: o.buildings.filter((b) => selected.has(key(o.report_type.id, b.id))),
      }))
      .filter((i) => i.picked.length > 0)
      .map((i) => ({ report_type_item_id: i.report_type_item_id, building_ids: i.picked.flatMap((b) => (b.id === null ? [] : [b.id])) }))
    setSaving(true)
    setError(null)
    setConflicts([])
    try {
      await periodicReportsApi.create(projectId, folderId, items)
      onChanged()
      onClose()
    } catch (err) {
      setError(reportsErrorMessage(err, 'יצירת הדוחות נכשלה'))
      const found = reportConflicts(err)
      setConflicts(found)
      if (found.length > 0) await load(true)
    } finally {
      setSaving(false)
    }
  }

  const restore = async (reportId: number) => {
    setRestoring(reportId)
    setError(null)
    try {
      await periodicReportsApi.restore(projectId, reportId)
      onChanged()
      await load(true)
    } catch (err) {
      setError(reportsErrorMessage(err, 'שחזור הדוח נכשל'))
    } finally {
      setRestoring(null)
    }
  }

  const count = selected.size

  return (
    <CollectionModal
      isOpen={isOpen}
      onClose={onClose}
      icon={FilePlus2}
      title="הוספת דוחות"
      subtitle="דוח אחד נוצר לכל כתובת שנבחרה, בסטטוס בהכנה"
      maxWidth="max-w-2xl"
      closeOnBackdropClick={false}
      footer={(
        <>
          <PrimaryButton onClick={submit} disabled={saving || loading || count === 0}>
            {saving ? 'יוצר…' : count > 1 ? `יצירת ${count} דוחות` : 'יצירת דוח'}
          </PrimaryButton>
          <SecondaryButton onClick={onClose} disabled={saving}>ביטול</SecondaryButton>
        </>
      )}
    >
      <ErrorBanner message={error} />
      {conflicts.length > 0 && (
        <ul className="-mt-2 list-disc pr-5 text-sm text-red-700 dark:text-red-300">
          {conflicts.map((c) => (
            <li key={key(c.report_type_item_id, c.building_id)}>
              {names.types.get(c.report_type_item_id) ?? 'סוג דוח'}
              {c.building_id !== null && ` · ${names.buildings.get(c.building_id) ?? 'כתובת'}`}
              {' — '}{BLOCKED_REASONS[c.existing.state]}
            </li>
          ))}
        </ul>
      )}

      {loading && options.length === 0 ? (
        <div className="space-y-3" aria-busy>
          {[0, 1].map((i) => <div key={i} className="h-24 rounded-xl bg-gray-100 dark:bg-gray-700 animate-pulse" />)}
        </div>
      ) : options.length === 0 ? (
        <p className="rounded-xl bg-gray-50 dark:bg-gray-900/40 px-4 py-6 text-center text-sm text-gray-600 dark:text-gray-300">
          אין סוגי דוחות פעילים המשויכים לסוג התיקייה הזה. אפשר לשייך סוגי דוחות במסך הצ׳קליסטים.
        </p>
      ) : (
        options.map((option) => {
          const available = option.buildings.filter((b) => b.available)
          const pickedHere = available.filter((b) => selected.has(key(option.report_type.id, b.id))).length
          const allPicked = available.length > 0 && pickedHere === available.length
          const noBuilding = option.buildings.length === 1 && option.buildings[0].id === null
          return (
            <fieldset key={option.report_type.id} className="rounded-xl border border-gray-200 dark:border-gray-700">
              <legend className="sr-only">{option.report_type.name}</legend>
              <div className="flex items-center justify-between gap-3 border-b border-gray-100 dark:border-gray-700 px-4 py-2.5">
                <span className="font-semibold text-gray-900 dark:text-white">{option.report_type.name}</span>
                {!noBuilding && available.length > 1 && (
                  <button type="button" onClick={() => toggleType(option, !allPicked)}
                    className="text-xs font-medium text-blue-600 hover:text-blue-800 dark:text-blue-400">
                    {allPicked ? 'ניקוי הבחירה' : 'בחירת כל הזמינות'}
                  </button>
                )}
              </div>
              <ul className="divide-y divide-gray-100 dark:divide-gray-700">
                {option.buildings.map((b) => {
                  const k = key(option.report_type.id, b.id)
                  const label = b.name ?? 'דוח ללא כתובת (לתיקייה אין בניינים)'
                  return (
                    <li key={k} className="flex items-center justify-between gap-3 px-4 py-2">
                      <label className={cn('flex min-w-0 items-center gap-3', b.available ? 'cursor-pointer' : 'cursor-not-allowed')}>
                        <input type="checkbox" className="h-4 w-4 rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                          checked={selected.has(k)} disabled={!b.available || saving} onChange={() => toggle(k)} />
                        <span className="min-w-0">
                          <span className={cn('block text-sm', b.available ? 'text-gray-900 dark:text-white' : 'text-gray-400 dark:text-gray-500')}>
                            {label}
                          </span>
                          {b.existing && (
                            <span className="block text-xs text-gray-500 dark:text-gray-400">{BLOCKED_REASONS[b.existing.state]}</span>
                          )}
                        </span>
                      </label>
                      {b.existing?.state === 'archived' && (
                        <button type="button" onClick={() => restore(b.existing!.report_id)} disabled={restoring !== null || saving}
                          className="inline-flex flex-shrink-0 items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-50 dark:text-blue-300 dark:hover:bg-blue-950/40 disabled:opacity-50">
                          <ArchiveRestore className="h-3.5 w-3.5" />
                          {restoring === b.existing.report_id ? 'משחזר…' : 'שחזור הדוח הקיים'}
                        </button>
                      )}
                    </li>
                  )
                })}
              </ul>
            </fieldset>
          )
        })
      )}
    </CollectionModal>
  )
}
