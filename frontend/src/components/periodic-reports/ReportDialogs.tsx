import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { CalendarClock, CalendarPlus, PlayCircle, RotateCcw } from 'lucide-react'
import CollectionModal, { ErrorBanner, Field, PrimaryButton, SecondaryButton } from '../collection/CollectionModal'
import { FIELD_CLASS } from '../collection/collectionUtils'
import SearchableMultiSelect, { type ComboOption } from '../task-management/SearchableMultiSelect'
import type { UserForTask } from '../../pages/TaskCalendar'
import {
  formatDate,
  periodicityLabel,
  periodicReportsApi,
  reportsErrorMessage,
  type PeriodicReport,
  type ReportCycle,
  type StartOption,
} from '../../lib/periodicReportsApi'

/** Shared chrome: a small dialog with an error banner, a submit and a cancel button. */
function Dialog({ isOpen, onClose, icon, title, subtitle, submitLabel, canSubmit, onSubmit, children }: {
  isOpen: boolean; onClose: () => void; icon: React.ComponentType<{ className?: string }>; title: string
  subtitle?: string; submitLabel: string; canSubmit: boolean; onSubmit: () => Promise<void>; children: ReactNode
}) {
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { if (isOpen) setError(null) }, [isOpen])
  const submit = async () => {
    setSaving(true)
    setError(null)
    try {
      await onSubmit()
      onClose()
    } catch (err) {
      setError(reportsErrorMessage(err, 'הפעולה נכשלה'))
    } finally {
      setSaving(false)
    }
  }
  return (
    <CollectionModal isOpen={isOpen} onClose={onClose} icon={icon} title={title} subtitle={subtitle} closeOnBackdropClick={false}
      footer={(
        <>
          <PrimaryButton onClick={submit} disabled={saving || !canSubmit}>{saving ? 'שומר…' : submitLabel}</PrimaryButton>
          <SecondaryButton onClick={onClose} disabled={saving}>ביטול</SecondaryButton>
        </>
      )}>
      <form onSubmit={(e) => { e.preventDefault(); if (canSubmit && !saving) submit() }} className="flex flex-col gap-4">
        <ErrorBanner message={error} />
        {children}
        <button type="submit" hidden aria-hidden />
      </form>
    </CollectionModal>
  )
}

interface ReportDialogProps {
  isOpen: boolean
  report: PeriodicReport
  onClose: () => void
  onDone: (report: PeriodicReport) => void
}

/** Complete Setup: a periodic report needs a start date (becomes active); otherwise the date
 *  is optional and stays empty unless entered (becomes inactive). */
export function CompleteSetupDialog({ isOpen, report, onClose, onDone }: ReportDialogProps) {
  const [start, setStart] = useState('')
  useEffect(() => { if (isOpen) setStart('') }, [isOpen])
  const periodic = report.periodicity !== null
  return (
    <Dialog isOpen={isOpen} onClose={onClose} icon={PlayCircle} title="השלמת הגדרה" submitLabel="השלמת הגדרה"
      subtitle={periodic ? `${periodicityLabel(report.periodicity)} · הדוח יהפוך לפעיל` : 'ללא מחזוריות · הדוח יהפוך ללא פעיל'}
      canSubmit={!periodic || start !== ''}
      onSubmit={async () => onDone(await periodicReportsApi.completeSetup(report.project_id, report.id, start || null))}>
      <Field label="תאריך התחלה" required={periodic}>
        <input type="date" className={FIELD_CLASS} value={start} onChange={(e) => setStart(e.target.value)} autoFocus />
      </Field>
      <p className="text-xs text-gray-500 dark:text-gray-400">
        {periodic
          ? 'ייפתח המחזור הראשון, ותאריך הסיום יחושב לפי המחזוריות.'
          : 'ייפתח מחזור אחד ללא תאריך סיום. אם לא יוזן תאריך, המחזור יישאר ללא תאריך התחלה.'}
      </p>
    </Dialog>
  )
}

function StartChoice({ value, onChange, date, onDate, previousEnd }: {
  value: StartOption; onChange: (v: StartOption) => void; date: string; onDate: (v: string) => void; previousEnd: string | null
}) {
  const choices: { value: StartOption; label: string; disabled?: boolean }[] = [
    { value: 'previous_end', label: previousEnd ? `תאריך הסיום הקודם (${formatDate(previousEnd)})` : 'תאריך הסיום הקודם', disabled: !previousEnd },
    { value: 'today', label: 'היום' },
    { value: 'date', label: 'תאריך אחר' },
  ]
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1.5 text-xs font-semibold text-gray-600 dark:text-gray-300">תאריך התחלה</legend>
      {choices.map((c) => (
        <label key={c.value} className="flex items-center gap-2 text-sm text-gray-800 dark:text-gray-200">
          <input type="radio" name="start" value={c.value} checked={value === c.value} disabled={c.disabled}
            onChange={() => onChange(c.value)} className="text-blue-600 focus:ring-blue-500" />
          <span className={c.disabled ? 'text-gray-400' : undefined}>{c.label}</span>
        </label>
      ))}
      {value === 'date' && (
        <input type="date" className={FIELD_CLASS} value={date} onChange={(e) => onDate(e.target.value)} aria-label="תאריך התחלה" />
      )}
    </fieldset>
  )
}

/** A manual new cycle of an active, tracked report. */
export function NewCycleDialog({ isOpen, report, onClose, onDone }: ReportDialogProps) {
  const previousEnd = report.current_cycle?.end_date ?? null
  const [option, setOption] = useState<StartOption>('previous_end')
  const [date, setDate] = useState('')
  useEffect(() => { if (isOpen) { setOption(previousEnd ? 'previous_end' : 'today'); setDate('') } }, [isOpen, previousEnd])
  return (
    <Dialog isOpen={isOpen} onClose={onClose} icon={CalendarPlus} title="חידוש אישור" submitLabel="חידוש אישור"
      subtitle={`${periodicityLabel(report.periodicity)} · תאריך הסיום יחושב אוטומטית`}
      canSubmit={option !== 'date' || date !== ''}
      onSubmit={async () => {
        await periodicReportsApi.createCycle(report.project_id, report.id,
          option === 'date' ? { start_option: option, start_date: date } : { start_option: option })
        onDone(await periodicReportsApi.get(report.project_id, report.id))
      }}>
      <StartChoice value={option} onChange={setOption} date={date} onDate={setDate} previousEnd={previousEnd} />
    </Dialog>
  )
}

/** Resume tracking: reopen the current cycle with a new end date, or open a new cycle. */
export function ResumeTrackingDialog({ isOpen, report, onClose, onDone }: ReportDialogProps) {
  const [mode, setMode] = useState<'reopen' | 'new_cycle'>('reopen')
  const [end, setEnd] = useState('')
  const [option, setOption] = useState<StartOption>('today')
  const [date, setDate] = useState('')
  useEffect(() => { if (isOpen) { setMode('reopen'); setEnd(''); setOption('today'); setDate('') } }, [isOpen])
  const canSubmit = mode === 'reopen' ? end !== '' : option !== 'date' || date !== ''
  return (
    <Dialog isOpen={isOpen} onClose={onClose} icon={RotateCcw} title="חידוש מעקב" submitLabel="חידוש מעקב" canSubmit={canSubmit}
      onSubmit={async () => onDone(await periodicReportsApi.resumeTracking(report.project_id, report.id,
        mode === 'reopen' ? { mode, end_date: end }
          : option === 'date' ? { mode, start_option: option, start_date: date } : { mode, start_option: option }))}>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1.5 text-xs font-semibold text-gray-600 dark:text-gray-300">אופן החידוש</legend>
        <label className="flex items-center gap-2 text-sm"><input type="radio" name="mode" checked={mode === 'reopen'} onChange={() => setMode('reopen')} />
          המשך המחזור הנוכחי עם תאריך סיום חדש</label>
        <label className="flex items-center gap-2 text-sm"><input type="radio" name="mode" checked={mode === 'new_cycle'} onChange={() => setMode('new_cycle')} />
          חידוש אישור (המחזור הנוכחי נשמר בהיסטוריה)</label>
      </fieldset>
      {mode === 'reopen' ? (
        <Field label="תאריך סיום" required>
          <input type="date" className={FIELD_CLASS} value={end} min={report.current_cycle?.start_date ?? undefined}
            onChange={(e) => setEnd(e.target.value)} />
        </Field>
      ) : (
        <StartChoice value={option} onChange={setOption} date={date} onDate={setDate} previousEnd={null} />
      )}
    </Dialog>
  )
}

/** Edit the current cycle: dates (the end date can't be removed) and its own assignees. */
export function CycleEditDialog({ isOpen, report, cycle, users, onClose, onDone }: ReportDialogProps & {
  cycle: ReportCycle; users: UserForTask[]
}) {
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [primary, setPrimary] = useState<number | ''>('')
  const [extra, setExtra] = useState<number[]>([])
  useEffect(() => {
    if (!isOpen) return
    setStart(cycle.start_date ?? '')
    setEnd(cycle.end_date ?? '')
    setPrimary(cycle.primary_assignee?.id ?? '')
    setExtra(cycle.assignees.map((u) => u.id))
  }, [isOpen, cycle])
  const options = useMemo<ComboOption[]>(
    () => users.filter((u) => u.id !== primary).map((u) => ({ id: u.id, label: u.full_name })), [users, primary])
  const hasEnd = cycle.end_date !== null
  const canSubmit = (!hasEnd || end !== '') && (cycle.periodicity === null || start !== '')
  return (
    <Dialog isOpen={isOpen} onClose={onClose} icon={CalendarClock} title={`עריכת ${cycle.cycle_no}. ${report.name}`} submitLabel="שמירה"
      subtitle="שינוי כאן חל על המחזור הנוכחי בלבד" canSubmit={canSubmit}
      onSubmit={async () => {
        await periodicReportsApi.updateCycle(report.project_id, report.id, cycle.id, {
          start_date: start || null,
          ...(hasEnd ? { end_date: end } : {}),
          primary_assignee_id: primary === '' ? null : primary,
          assignee_ids: extra.filter((id) => id !== primary),
        })
        onDone(await periodicReportsApi.get(report.project_id, report.id))
      }}>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Field label="תאריך התחלה" required={cycle.periodicity !== null}>
          <input type="date" className={FIELD_CLASS} value={start} onChange={(e) => setStart(e.target.value)} />
        </Field>
        <Field label="תאריך סיום" required={hasEnd}>
          <input type="date" className={FIELD_CLASS} value={end} min={start || undefined} disabled={!hasEnd}
            onChange={(e) => setEnd(e.target.value)} />
        </Field>
      </div>
      {!hasEnd && <p className="-mt-2 text-xs text-gray-500 dark:text-gray-400">למחזור אין תאריך סיום. קביעת תאריך סיום נעשית דרך חידוש מעקב.</p>}
      <Field label="אחראי ראשי">
        <select className={FIELD_CLASS} value={primary} onChange={(e) => setPrimary(e.target.value ? Number(e.target.value) : '')}>
          <option value="">ללא</option>
          {users.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
        </select>
      </Field>
      <SearchableMultiSelect label="אחראים נוספים" options={options} selectedIds={extra.filter((id) => id !== primary)}
        onChange={setExtra} placeholder="בחירת אחראים" emptyText="אין משתמשים" />
    </Dialog>
  )
}
