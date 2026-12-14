import { useCallback, useEffect, useState } from 'react'
import { FilePlus2, Minus, Plus } from 'lucide-react'
import CollectionModal, { ErrorBanner, PrimaryButton, SecondaryButton } from '../collection/CollectionModal'
import { FIELD_CLASS } from '../collection/collectionUtils'
import { cn } from '../../lib/utils'
import {
  periodicReportsApi,
  reportsErrorMessage,
  type BuildingOption,
  type ReportTypeOption,
} from '../../lib/periodicReportsApi'

interface Props {
  isOpen: boolean
  projectId: number
  folderId: number
  onClose: () => void
  /** Called after reports were created. */
  onChanged: () => void
}

/** The server's limit for one request. */
const MAX_REPORTS = 100

/** Draft key per (report type, building); building null = a report without a building. */
const key = (typeId: number, buildingId: number | null) => `${typeId}:${buildingId ?? '-'}`

const normalized = (name: string) => name.trim().replace(/\s+/g, ' ').toLowerCase()

/** Whether two reports of the type in this building would carry the same name (archived ones aside). */
function hasSameName(names: string[], option: BuildingOption, typeName: string): boolean {
  const all = [
    ...option.existing.filter((e) => e.state !== 'archived').map((e) => normalized(e.name)),
    ...names.map((n) => normalized(n) || normalized(typeName)),
  ]
  return new Set(all).size < all.length
}

function existingLabel(option: BuildingOption): string | null {
  const archived = option.existing.filter((e) => e.state === 'archived').length
  const current = option.existing.length - archived
  const parts = [
    current === 1 ? 'קיים דוח אחד' : current > 1 ? `קיימים ${current} דוחות` : null,
    archived === 1 ? 'דוח אחד בארכיון' : archived > 1 ? `${archived} דוחות בארכיון` : null,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : null
}

/**
 * Add reports to a folder: one list per linked report type with ALL the folder's buildings.
 * For each building the user chooses how many reports to create and may name each one (one
 * per elevator, for example). Reports the building already has are shown as information and
 * block nothing; the same name twice only gets a note. Creation is atomic on the server.
 */
export default function AddReportsModal({ isOpen, projectId, folderId, onClose, onChanged }: Props) {
  const [options, setOptions] = useState<ReportTypeOption[]>([])
  /** The names of the reports to create, per type and building. */
  const [drafts, setDrafts] = useState<Record<string, string[]>>({})
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setOptions(await periodicReportsApi.options(projectId, folderId))
    } catch (err) {
      setError(reportsErrorMessage(err, 'טעינת סוגי הדוחות נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [projectId, folderId])

  useEffect(() => {
    if (!isOpen) return
    setError(null)
    setDrafts({})
    load()
  }, [isOpen, load])

  const namesOf = (k: string) => drafts[k] ?? []
  const count = Object.values(drafts).reduce((sum, names) => sum + names.length, 0)

  const add = (k: string, typeName: string) => setDrafts((prev) => ({ ...prev, [k]: [...(prev[k] ?? []), typeName] }))
  const remove = (k: string) => setDrafts((prev) => ({ ...prev, [k]: (prev[k] ?? []).slice(0, -1) }))
  const rename = (k: string, index: number, name: string) =>
    setDrafts((prev) => ({ ...prev, [k]: (prev[k] ?? []).map((n, i) => (i === index ? name : n)) }))

  /** One report for every building that has none chosen yet. */
  const addToAll = (option: ReportTypeOption) => setDrafts((prev) => {
    const next = { ...prev }
    option.buildings.forEach((b) => {
      const k = key(option.report_type.id, b.id)
      if (!next[k]?.length) next[k] = [option.report_type.name]
    })
    return next
  })

  const submit = async () => {
    const items = options.flatMap((o) => o.buildings.flatMap((b) => namesOf(key(o.report_type.id, b.id)).map((name) => ({
      report_type_item_id: o.report_type.id, building_id: b.id, name: name.trim() || null,
    }))))
    setSaving(true)
    setError(null)
    try {
      await periodicReportsApi.create(projectId, folderId, items)
      onChanged()
      onClose()
    } catch (err) {
      setError(reportsErrorMessage(err, 'יצירת הדוחות נכשלה'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <CollectionModal
      isOpen={isOpen}
      onClose={onClose}
      icon={FilePlus2}
      title="הוספת דוחות"
      subtitle="בחרו כמה דוחות ליצור לכל בניין. הדוחות ייווצרו במצב בהכנה"
      maxWidth="max-w-2xl"
      closeOnBackdropClick={false}
      footer={(
        <>
          <PrimaryButton onClick={submit} disabled={saving || loading || count === 0 || count > MAX_REPORTS}>
            {saving ? 'יוצר…' : count > 1 ? `יצירת ${count} דוחות` : 'יצירת דוח'}
          </PrimaryButton>
          <SecondaryButton onClick={onClose} disabled={saving}>ביטול</SecondaryButton>
        </>
      )}
    >
      <ErrorBanner message={error ?? (count > MAX_REPORTS ? `אפשר ליצור עד ${MAX_REPORTS} דוחות בפעם אחת.` : null)} />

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
          const type = option.report_type
          return (
            <fieldset key={type.id} className="rounded-xl border border-gray-200 dark:border-gray-700">
              <legend className="sr-only">{type.name}</legend>
              <div className="flex items-center justify-between gap-3 border-b border-gray-100 dark:border-gray-700 px-4 py-2.5">
                <span className="font-semibold text-gray-900 dark:text-white">{type.name}</span>
                {option.buildings.some((b) => namesOf(key(type.id, b.id)).length === 0) && option.buildings.length > 1 && (
                  <button type="button" onClick={() => addToAll(option)} disabled={saving}
                    className="text-xs font-medium text-blue-600 hover:text-blue-800 dark:text-blue-400">
                    דוח לכל בניין
                  </button>
                )}
              </div>
              <ul className="divide-y divide-gray-100 dark:divide-gray-700">
                {option.buildings.map((b) => {
                  const k = key(type.id, b.id)
                  const names = namesOf(k)
                  const label = b.name ?? 'דוח ללא בניין (לתיקייה אין בניינים)'
                  const existing = existingLabel(b)
                  const sameName = names.length > 0 && hasSameName(names, b, type.name)
                  return (
                    <li key={k} className={cn('px-4 py-2.5', names.length > 0 && 'bg-blue-50/40 dark:bg-blue-950/20')}>
                      <div className="flex items-center justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-sm font-medium text-gray-900 dark:text-white">{label}</div>
                          {existing && <div className="text-xs text-gray-500 dark:text-gray-400">{existing}</div>}
                        </div>
                        <div role="group" aria-label={`כמות דוחות: ${type.name}, ${label}`} className="flex flex-shrink-0 items-center gap-1">
                          <StepButton label={`הפחתת דוח: ${type.name}, ${label}`} disabled={saving || names.length === 0} onClick={() => remove(k)}>
                            <Minus className="h-4 w-4" aria-hidden />
                          </StepButton>
                          <output className="w-8 text-center text-sm font-semibold tabular-nums text-gray-900 dark:text-white">{names.length}</output>
                          <StepButton label={`הוספת דוח: ${type.name}, ${label}`} disabled={saving || count >= MAX_REPORTS} onClick={() => add(k, type.name)}>
                            <Plus className="h-4 w-4" aria-hidden />
                          </StepButton>
                        </div>
                      </div>
                      {names.length > 0 && (
                        <div className="mt-2 space-y-2">
                          {names.map((name, i) => (
                            <input key={i} value={name} maxLength={255} disabled={saving} placeholder={type.name}
                              aria-label={`שם דוח ${i + 1}: ${type.name}, ${label}`} className={FIELD_CLASS}
                              onChange={(e) => rename(k, i, e.target.value)} />
                          ))}
                          {sameName && (
                            <p className="text-xs text-amber-700 dark:text-amber-400">
                              יש כמה דוחות באותו שם בבניין הזה. כדאי לתת לכל אחד שם שונה, למשל "מעלית צפונית".
                            </p>
                          )}
                        </div>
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

function StepButton({ label, disabled, onClick, children }: {
  label: string; disabled: boolean; onClick: () => void; children: React.ReactNode
}) {
  return (
    <button type="button" aria-label={label} disabled={disabled} onClick={onClick}
      className="flex h-8 w-8 items-center justify-center rounded-lg border border-gray-200 bg-white text-gray-700 transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 disabled:opacity-40 disabled:pointer-events-none dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:bg-gray-700">
      {children}
    </button>
  )
}
