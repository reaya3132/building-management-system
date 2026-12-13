import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Archive, ArchiveRestore, CalendarPlus, Lock, Pencil, PauseCircle, PlayCircle, RotateCcw, Trash2, X,
} from 'lucide-react'
import ConfirmationModal from '../ConfirmationModal'
import { Field } from '../collection/CollectionModal'
import { FIELD_CLASS } from '../collection/collectionUtils'
import SearchableMultiSelect, { type ComboOption } from '../task-management/SearchableMultiSelect'
import type { UserForTask } from '../../pages/TaskCalendar'
import { cn } from '../../lib/utils'
import {
  formatDate,
  formatDateTime,
  periodicityLabel,
  periodicReportsApi,
  reportState,
  reportsErrorMessage,
  UNIT_OPTIONS,
  type HistoryEntry,
  type PeriodicityUnit,
  type PeriodicReport,
  type ReportCycle,
  type ReportInput,
} from '../../lib/periodicReportsApi'
import { Alert, StateBadge, TD, TEXT_BUTTON, TH, Validity } from './reportUi'
import { CompleteSetupDialog, CycleEditDialog, NewCycleDialog, ResumeTrackingDialog } from './ReportDialogs'

interface Props {
  projectId: number
  reportId: number
  canManage: boolean
  users: UserForTask[]
  onClose: () => void
  /** The report changed (or was deleted): the folder's list should refresh. */
  onChanged: () => void
}

const HISTORY_LABELS: Record<string, string> = {
  created: 'הדוח נוצר',
  updated: 'פרטי הדוח עודכנו',
  setup_completed: 'ההגדרה הושלמה',
  deleted: 'הדוח נמחק',
  archived: 'הועבר לארכיון',
  restored: 'שוחזר מהארכיון',
  archived_with_folder: 'הועבר לארכיון יחד עם התיקייה',
  restored_with_folder: 'שוחזר יחד עם התיקייה',
  tracking_stopped: 'המעקב הופסק',
  tracking_resumed: 'המעקב חודש',
  cycle_created: 'נפתח מחזור חדש',
  cycle_updated: 'המחזור הנוכחי עודכן',
}

type DialogName = 'setup' | 'cycle' | 'resume' | 'editCycle' | 'stop' | 'archive' | 'delete' | null

interface Draft {
  name: string
  description: string
  details: string
  periodicityValue: string
  periodicityUnit: PeriodicityUnit
  reminderDays: string
  primary: number | ''
  extra: number[]
}

function draftOf(r: PeriodicReport): Draft {
  return {
    name: r.name,
    description: r.description ?? '',
    details: r.details ?? '',
    periodicityValue: r.periodicity ? String(r.periodicity.value) : '',
    periodicityUnit: r.periodicity?.unit ?? 'month',
    reminderDays: r.reminder_days ? String(r.reminder_days) : '',
    primary: r.primary_assignee?.id ?? '',
    extra: r.assignees.map((u) => u.id),
  }
}

/** Only the changed fields, as the API expects (null clears a field). */
function changes(r: PeriodicReport, d: Draft): ReportInput {
  const out: ReportInput = {}
  if (d.name.trim() !== r.name) out.name = d.name.trim()
  if ((d.description.trim() || null) !== r.description) out.description = d.description.trim() || null
  if ((d.details.trim() || null) !== r.details) out.details = d.details.trim() || null
  const periodicity = d.periodicityValue ? { value: Number(d.periodicityValue), unit: d.periodicityUnit } : null
  if (JSON.stringify(periodicity) !== JSON.stringify(r.periodicity)) out.periodicity = periodicity
  const days = d.reminderDays ? Number(d.reminderDays) : null
  if (days !== r.reminder_days) out.reminder_days = days
  const primary = d.primary === '' ? null : d.primary
  if (primary !== (r.primary_assignee?.id ?? null)) out.primary_assignee_id = primary
  const extra = d.extra.filter((id) => id !== primary)
  if (JSON.stringify(extra) !== JSON.stringify(r.assignees.map((u) => u.id))) out.assignee_ids = extra
  return out
}

function Section({ title, action, children }: { title: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-gray-900 dark:text-white">{title}</h3>
        {action}
      </div>
      {children}
    </section>
  )
}

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-gray-500 dark:text-gray-400">{label}</dt>
      <dd className="mt-0.5 text-sm text-gray-900 dark:text-white">{children}</dd>
    </div>
  )
}

/**
 * A report in a side panel: actions that fit its state and the user's permission, its
 * editable details, the current cycle, all cycles and the history. Every action goes to
 * the server and the panel shows the server's answer.
 */
export default function ReportPanel({ projectId, reportId, canManage, users, onClose, onChanged }: Props) {
  const [report, setReport] = useState<PeriodicReport | null>(null)
  const [cycles, setCycles] = useState<ReportCycle[]>([])
  const [history, setHistory] = useState<HistoryEntry[] | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<DialogName>(null)
  const panelRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [r, c] = await Promise.all([periodicReportsApi.get(projectId, reportId), periodicReportsApi.cycles(projectId, reportId)])
      setReport(r)
      setDraft(draftOf(r))
      setCycles(c)
      setHistory(null)
      setError(null)
    } catch (err) {
      setError(reportsErrorMessage(err, 'טעינת הדוח נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [projectId, reportId])

  useEffect(() => { load() }, [load])
  useEffect(() => { panelRef.current?.focus() }, [reportId])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && dialog === null) onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [dialog, onClose])

  /** After a change: show the server's report, refresh cycles and the folder list. */
  const applied = async (r: PeriodicReport) => {
    setReport(r)
    setDraft(draftOf(r))
    setCycles(await periodicReportsApi.cycles(projectId, reportId).catch(() => cycles))
    setHistory(null)
    onChanged()
  }

  const run = async (action: () => Promise<PeriodicReport | void>, fallback: string) => {
    setBusy(true)
    setError(null)
    try {
      const r = await action()
      if (r) await applied(r)
    } catch (err) {
      setError(reportsErrorMessage(err, fallback))
    } finally {
      setBusy(false)
      setDialog(null)
    }
  }

  const userOptions = useMemo<ComboOption[]>(
    () => users.filter((u) => u.id !== draft?.primary).map((u) => ({ id: u.id, label: u.full_name })), [users, draft?.primary])

  if (!report || !draft) {
    return (
      <PanelShell panelRef={panelRef} onClose={onClose} title={loading ? 'טוען…' : 'הדוח'}>
        {loading ? <div className="space-y-3">{[0, 1, 2].map((i) => <div key={i} className="h-16 rounded-xl bg-gray-100 dark:bg-gray-700 animate-pulse" />)}</div>
          : <Alert message={error} />}
      </PanelShell>
    )
  }

  const state = reportState(report)
  const editable = canManage && !report.read_only && !report.is_archived
  const stopped = report.tracking_stopped_at !== null
  const current = report.current_cycle
  const pending = changes(report, draft)
  const dirty = Object.keys(pending).length > 0
  const draftValid = draft.name.trim() !== '' && (report.lifecycle_state !== 'active' || draft.periodicityValue !== '')

  const saveDetails = () => run(() => periodicReportsApi.update(projectId, report.id, pending), 'שמירת הפרטים נכשלה')
  const loadHistory = async () => {
    try { setHistory(await periodicReportsApi.history(projectId, report.id)) } catch (err) { setError(reportsErrorMessage(err, 'טעינת ההיסטוריה נכשלה')) }
  }

  return (
    <PanelShell panelRef={panelRef} onClose={onClose} title={report.name}
      subtitle={(
        <span className="flex flex-wrap items-center gap-2">
          <StateBadge state={state} />
          <span>{report.report_type.name}</span>
          {report.building && <span>· {report.building.name}</span>}
        </span>
      )}>
      <div className="space-y-6">
        {report.read_only && (
          <div className="flex items-center gap-2 rounded-lg bg-gray-100 dark:bg-gray-700/60 px-3 py-2 text-sm text-gray-700 dark:text-gray-200">
            <Lock className="h-4 w-4 flex-shrink-0" />התיקייה בארכיון: הדוח זמין לצפייה בלבד. כדי לבצע שינויים יש לשחזר את התיקייה.
          </div>
        )}
        {report.is_archived && !report.read_only && (
          <div className="rounded-lg bg-gray-100 dark:bg-gray-700/60 px-3 py-2 text-sm text-gray-700 dark:text-gray-200">
            הדוח בארכיון{report.archived_at ? ` מאז ${formatDateTime(report.archived_at)}` : ''}.
          </div>
        )}
        <Alert message={error} onDismiss={() => setError(null)} />

        {canManage && !report.read_only && (
          <div className="flex flex-wrap gap-2" role="toolbar" aria-label="פעולות על הדוח">
            {report.is_archived ? (
              <button type="button" className={TEXT_BUTTON} disabled={busy}
                onClick={() => run(() => periodicReportsApi.restore(projectId, report.id), 'שחזור הדוח נכשל')}>
                <ArchiveRestore className="h-4 w-4" />שחזור
              </button>
            ) : (
              <>
                {report.lifecycle_state === 'preparation' && (
                  <button type="button" className={cn(TEXT_BUTTON, 'border-blue-200 text-blue-700 dark:border-blue-900 dark:text-blue-300')}
                    disabled={busy} onClick={() => setDialog('setup')}>
                    <PlayCircle className="h-4 w-4" />השלמת הגדרה
                  </button>
                )}
                {report.lifecycle_state === 'active' && !stopped && (
                  <>
                    <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('cycle')}>
                      <CalendarPlus className="h-4 w-4" />מחזור חדש
                    </button>
                    <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('stop')}>
                      <PauseCircle className="h-4 w-4" />הפסקת מעקב
                    </button>
                  </>
                )}
                {report.lifecycle_state === 'active' && stopped && (
                  <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('resume')}>
                    <RotateCcw className="h-4 w-4" />חידוש מעקב
                  </button>
                )}
                <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('archive')}>
                  <Archive className="h-4 w-4" />העברה לארכיון
                </button>
                {report.lifecycle_state === 'preparation' && (
                  <button type="button" className={cn(TEXT_BUTTON, 'text-red-600 dark:text-red-400')} disabled={busy} onClick={() => setDialog('delete')}>
                    <Trash2 className="h-4 w-4" />מחיקה
                  </button>
                )}
              </>
            )}
          </div>
        )}

        <Section title="מצב נוכחי">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl border border-gray-200 dark:border-gray-700 p-4">
            <Meta label="תוקף"><Validity color={report.validity_color} withLabel /></Meta>
            <Meta label="מחזוריות">{periodicityLabel(report.periodicity)}</Meta>
            <Meta label="מחזור נוכחי">{current ? `מחזור ${current.cycle_no}` : '—'}</Meta>
            <Meta label="תאריכים">
              {current ? `${formatDate(current.start_date)} – ${current.end_date ? formatDate(current.end_date) : 'ללא תאריך סיום'}` : '—'}
            </Meta>
            {stopped && <Meta label="המעקב הופסק">{formatDateTime(report.tracking_stopped_at)}{report.tracking_stopped_by ? ` · ${report.tracking_stopped_by.full_name}` : ''}</Meta>}
          </dl>
          {current && editable && (
            <button type="button" className={TEXT_BUTTON} onClick={() => setDialog('editCycle')} disabled={busy}>
              <Pencil className="h-4 w-4" />עריכת המחזור הנוכחי
            </button>
          )}
        </Section>

        <Section title="פרטי הדוח">
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (dirty && draftValid && !busy) saveDetails() }}>
            <Field label="שם" required>
              <input className={FIELD_CLASS} value={draft.name} maxLength={255} disabled={!editable}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
            </Field>
            <Field label="תיאור">
              <textarea className={cn(FIELD_CLASS, 'min-h-[4rem]')} value={draft.description} maxLength={5000} disabled={!editable}
                onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            </Field>
            <Field label="פרטים נוספים">
              <textarea className={cn(FIELD_CLASS, 'min-h-[5rem]')} value={draft.details} maxLength={5000} disabled={!editable}
                onChange={(e) => setDraft({ ...draft, details: e.target.value })} />
            </Field>
            {report.lifecycle_state !== 'inactive' && (
              <div className="grid grid-cols-2 gap-3">
                <Field label="מחזוריות: כל" required={report.lifecycle_state === 'active'}>
                  <input type="number" min={1} max={30} inputMode="numeric" className={FIELD_CLASS} value={draft.periodicityValue}
                    disabled={!editable} placeholder={report.lifecycle_state === 'active' ? undefined : 'ללא'}
                    onChange={(e) => setDraft({ ...draft, periodicityValue: e.target.value })} />
                </Field>
                <Field label="יחידה">
                  <select className={FIELD_CLASS} value={draft.periodicityUnit} disabled={!editable}
                    onChange={(e) => setDraft({ ...draft, periodicityUnit: e.target.value as PeriodicityUnit })}>
                    {UNIT_OPTIONS.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
                  </select>
                </Field>
              </div>
            )}
            {report.lifecycle_state === 'active' && pending.periodicity !== undefined && (
              <p className="-mt-2 text-xs text-gray-500 dark:text-gray-400">שינוי המחזוריות יחול על מחזורים עתידיים בלבד.</p>
            )}
            <Field label="ימי תזכורת לפני תאריך הסיום">
              <input type="number" min={1} max={180} inputMode="numeric" className={FIELD_CLASS} value={draft.reminderDays}
                disabled={!editable} placeholder="ללא" onChange={(e) => setDraft({ ...draft, reminderDays: e.target.value })} />
            </Field>
            <Field label="אחראי ראשי">
              <select className={FIELD_CLASS} value={draft.primary} disabled={!editable}
                onChange={(e) => setDraft({ ...draft, primary: e.target.value ? Number(e.target.value) : '' })}>
                <option value="">ללא</option>
                {users.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
                {draft.primary !== '' && !users.some((u) => u.id === draft.primary) && report.primary_assignee && (
                  <option value={report.primary_assignee.id}>{report.primary_assignee.full_name}</option>
                )}
              </select>
            </Field>
            {editable ? (
              <SearchableMultiSelect label="אחראים נוספים" options={userOptions}
                selectedIds={draft.extra.filter((id) => id !== draft.primary)}
                onChange={(ids) => setDraft({ ...draft, extra: ids })} placeholder="בחירת אחראים" emptyText="אין משתמשים" />
            ) : (
              <Meta label="אחראים נוספים">{report.assignees.length ? report.assignees.map((u) => u.full_name).join(', ') : '—'}</Meta>
            )}
            {editable && (
              <>
                <p className="text-xs text-gray-500 dark:text-gray-400">שינוי באחראים כאן יחול על מחזורים חדשים בלבד.</p>
                <div className="flex gap-2">
                  <button type="submit" disabled={!dirty || !draftValid || busy}
                    className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                    {busy ? 'שומר…' : 'שמירת שינויים'}
                  </button>
                  {dirty && (
                    <button type="button" className={TEXT_BUTTON} onClick={() => setDraft(draftOf(report))} disabled={busy}>ביטול שינויים</button>
                  )}
                </div>
              </>
            )}
          </form>
        </Section>

        <Section title="מחזורים">
          {cycles.length === 0 ? (
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {report.lifecycle_state === 'preparation' ? 'המחזור הראשון ייפתח בהשלמת ההגדרה.' : 'אין מחזורים.'}
            </p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-gray-200 dark:border-gray-700">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 dark:bg-gray-900/40 text-gray-500 dark:text-gray-400">
                  <tr><th className={TH}>#</th><th className={TH}>התחלה</th><th className={TH}>סיום</th><th className={TH}>מחזוריות</th><th className={TH}>אחראי</th></tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {cycles.map((c) => (
                    <tr key={c.id} className={c.is_current ? 'bg-blue-50/40 dark:bg-blue-950/20' : undefined}>
                      <td className={TD}>{c.cycle_no}{c.is_current && <span className="mr-1.5 text-xs text-blue-700 dark:text-blue-300">נוכחי</span>}</td>
                      <td className={TD}>{formatDate(c.start_date)}</td>
                      <td className={TD}>{c.end_date ? formatDate(c.end_date) : 'ללא'}</td>
                      <td className={TD}>{periodicityLabel(c.periodicity)}</td>
                      <td className={TD}>{c.primary_assignee?.full_name ?? '—'}{c.assignees.length > 0 && <span className="text-gray-500"> +{c.assignees.length}</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>

        <Section title="היסטוריה" action={history === null && (
          <button type="button" className="text-xs font-medium text-blue-600 hover:text-blue-800 dark:text-blue-400" onClick={loadHistory}>הצגה</button>
        )}>
          {history !== null && (history.length === 0 ? <p className="text-sm text-gray-500">אין רשומות.</p> : (
            <ol className="space-y-2">
              {history.map((h) => (
                <li key={h.id} className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                  <span className="text-gray-900 dark:text-white">{HISTORY_LABELS[h.action] ?? h.action}</span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">{h.user_name ?? 'מערכת'} · {formatDateTime(h.created_at)}</span>
                </li>
              ))}
            </ol>
          ))}
        </Section>

        <dl className="grid grid-cols-2 gap-3 border-t border-gray-100 dark:border-gray-700 pt-4">
          <Meta label="נוצר">{formatDateTime(report.created_at)}{report.created_by ? ` · ${report.created_by.full_name}` : ''}</Meta>
          {report.activated_at && <Meta label="ההגדרה הושלמה">{formatDateTime(report.activated_at)}</Meta>}
        </dl>
      </div>

      <CompleteSetupDialog isOpen={dialog === 'setup'} report={report} onClose={() => setDialog(null)} onDone={applied} />
      <NewCycleDialog isOpen={dialog === 'cycle'} report={report} onClose={() => setDialog(null)} onDone={applied} />
      <ResumeTrackingDialog isOpen={dialog === 'resume'} report={report} onClose={() => setDialog(null)} onDone={applied} />
      {current && (
        <CycleEditDialog isOpen={dialog === 'editCycle'} report={report} cycle={current} users={users}
          onClose={() => setDialog(null)} onDone={applied} />
      )}
      <ConfirmationModal isOpen={dialog === 'stop'} onClose={() => setDialog(null)} variant="warning" loading={busy}
        title="הפסקת מעקב" confirmText="הפסקת מעקב"
        message="תאריך הסיום של המחזור הנוכחי יוסר. הדוח יישאר פעיל, וכל היסטוריית המחזורים תישמר."
        onConfirm={() => run(() => periodicReportsApi.stopTracking(projectId, report.id), 'הפסקת המעקב נכשלה')} />
      <ConfirmationModal isOpen={dialog === 'archive'} onClose={() => setDialog(null)} variant="warning" loading={busy}
        title="העברה לארכיון" confirmText="העברה לארכיון"
        message="הדוח יועבר לארכיון ויוצג רק ברשימת הארכיון של התיקייה. אפשר לשחזר אותו בכל עת."
        onConfirm={() => run(() => periodicReportsApi.archive(projectId, report.id), 'ההעברה לארכיון נכשלה')} />
      <ConfirmationModal isOpen={dialog === 'delete'} onClose={() => setDialog(null)} variant="danger" loading={busy}
        title="מחיקת דוח" confirmText="מחיקה"
        message="הדוח נמצא בהכנה ויימחק לצמיתות. לא ניתן לבטל פעולה זו."
        onConfirm={() => run(async () => {
          await periodicReportsApi.remove(projectId, report.id)
          onChanged()
          onClose()
        }, 'מחיקת הדוח נכשלה')} />
    </PanelShell>
  )
}

function PanelShell({ panelRef, title, subtitle, onClose, children }: {
  panelRef: React.RefObject<HTMLDivElement>; title: string; subtitle?: React.ReactNode; onClose: () => void; children: React.ReactNode
}) {
  return (
    <div className="fixed inset-0 z-40 flex justify-end" dir="rtl">
      <div className="absolute inset-0 bg-black/30" onClick={onClose} aria-hidden />
      <aside ref={panelRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title}
        className="relative ml-auto flex h-full w-full max-w-xl flex-col bg-white shadow-xl outline-none dark:bg-gray-800 sm:mr-0">
        <header className="flex items-start gap-3 border-b border-gray-100 px-5 py-4 dark:border-gray-700">
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-lg font-bold text-gray-900 dark:text-white">{title}</h2>
            {subtitle && <div className="mt-1 text-sm text-gray-500 dark:text-gray-400">{subtitle}</div>}
          </div>
          <button type="button" onClick={onClose} aria-label="סגירה"
            className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-gray-100 text-gray-500 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300">
            <X className="h-5 w-5" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-5 py-5">{children}</div>
      </aside>
    </div>
  )
}
