import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle, Archive, ArchiveRestore, CalendarPlus, Lock, Pencil, PlayCircle, RotateCcw, Trash2,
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
import { Alert, CyclesButton, PRIMARY_BUTTON, ReportPlace, StateBadge, TEXT_BUTTON, Validity } from './reportUi'
import { ActionBar, Card, LINK, PageShell, People, Row, Rows } from './pageParts'
import { CyclesView, CycleView } from './CycleViews'
import { CompleteSetupDialog, CycleEditDialog, NewCycleDialog, ResumeTrackingDialog } from './ReportDialogs'

interface Props {
  projectId: number
  reportId: number
  projectName?: string
  canManage: boolean
  users: UserForTask[]
  /** null = the report, 'all' = the page of its cycles, a number = the page of that cycle. */
  cyclesView: 'all' | number | null
  onCyclesView: (view: 'all' | number | null) => void
  /** Back to the list the report was opened from. */
  onClose: () => void
  onOpenProject: () => void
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

/**
 * A report as a full page: read only until editing is asked for, with the actions that fit
 * its state and the user's permission. Its cycles have pages of their own: all of them, and
 * each one. Every action goes to the server and the page shows the server's answer.
 */
export default function ReportPage({ projectId, reportId, projectName, canManage, users, cyclesView, onCyclesView, onClose, onOpenProject, onChanged }: Props) {
  const [report, setReport] = useState<PeriodicReport | null>(null)
  const [cycles, setCycles] = useState<ReportCycle[]>([])
  const [history, setHistory] = useState<HistoryEntry[] | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<DialogName>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)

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
  useEffect(() => { headingRef.current?.focus() }, [reportId, cyclesView, loading])

  /** After a change: show the server's report, refresh cycles and the folder list. */
  const applied = async (r: PeriodicReport) => {
    setReport(r)
    setDraft(draftOf(r))
    setEditing(false)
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
      <PageShell headingRef={headingRef} back={{ label: 'חזרה לרשימה', onClick: onClose }} projectName={projectName} onOpenProject={onOpenProject} title={loading ? 'טוען…' : 'הדוח'}>
        {loading ? <div className="space-y-3">{[0, 1, 2].map((i) => <div key={i} className="h-16 rounded-xl bg-gray-100 dark:bg-gray-700 animate-pulse" />)}</div>
          : <Alert message={error} />}
      </PageShell>
    )
  }

  const state = reportState(report)
  const expired = report.validity_color === 'red'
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

  const notices = (
    <>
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
    </>
  )
  const cycleDialog = current && (
    <CycleEditDialog isOpen={dialog === 'editCycle'} report={report} cycle={current} users={users}
      onClose={() => setDialog(null)} onDone={applied} />
  )

  if (cyclesView === 'all') {
    return (
      <PageShell headingRef={headingRef} title="כל המחזורים" back={{ label: 'חזרה לדוח', onClick: () => onCyclesView(null) }}
        projectName={projectName} onOpenProject={onOpenProject}>
        <CyclesView report={report} projectName={projectName} cycles={cycles} onOpen={onCyclesView} />
      </PageShell>
    )
  }

  if (cyclesView !== null) {
    const cycle = cycles.find((c) => c.id === cyclesView)
    return (
      <PageShell headingRef={headingRef} title={cycle ? `מחזור ${cycle.cycle_no}` : 'המחזור לא נמצא'}
        back={{ label: 'חזרה לכל המחזורים', onClick: () => onCyclesView('all') }} projectName={projectName} onOpenProject={onOpenProject}>
        {notices}
        {cycle && <CycleView report={report} projectName={projectName} cycle={cycle} onOpenReport={() => onCyclesView(null)} />}
        {cycle?.is_current && editable && (
          <ActionBar label="פעולות על המחזור">
            <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('editCycle')}>
              <Pencil className="h-4 w-4" />עריכת המחזור
            </button>
          </ActionBar>
        )}
        {cycleDialog}
      </PageShell>
    )
  }

  return (
    <PageShell headingRef={headingRef} title={report.name} eyebrow={report.report_type.name}
      back={{ label: 'חזרה לרשימה', onClick: onClose }} projectName={projectName} onOpenProject={onOpenProject}
      aside={!editing && <CyclesButton count={cycles.length} reportName={report.name} onClick={() => onCyclesView('all')} />}>
      {notices}
      {editing && editable ? (
        <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); if (dirty && draftValid && !busy) saveDetails() }}>
          <Card title="עריכת פרטי הדוח">
            <div className="max-w-3xl space-y-4 px-5 py-5">
                <Field label="שם" required>
                  <input className={FIELD_CLASS} value={draft.name} maxLength={255}
                    onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
                </Field>
                <Field label="תיאור">
                  <textarea className={cn(FIELD_CLASS, 'min-h-[4rem]')} value={draft.description} maxLength={5000}
                    onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
                </Field>
                <Field label="פרטים נוספים">
                  <textarea className={cn(FIELD_CLASS, 'min-h-[5rem]')} value={draft.details} maxLength={5000}
                    onChange={(e) => setDraft({ ...draft, details: e.target.value })} />
                </Field>
                {report.lifecycle_state !== 'inactive' && (
                  <div className="grid grid-cols-2 gap-3">
                    <Field label="מחזוריות: כל" required={report.lifecycle_state === 'active'}>
                      <input type="number" min={1} max={30} inputMode="numeric" className={FIELD_CLASS} value={draft.periodicityValue}
                        placeholder={report.lifecycle_state === 'active' ? undefined : 'ללא'}
                        onChange={(e) => setDraft({ ...draft, periodicityValue: e.target.value })} />
                    </Field>
                    <Field label="יחידה">
                      <select className={FIELD_CLASS} value={draft.periodicityUnit}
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
                    placeholder="ללא" onChange={(e) => setDraft({ ...draft, reminderDays: e.target.value })} />
                </Field>
                <Field label="אחראי ראשי">
                  <select className={FIELD_CLASS} value={draft.primary}
                    onChange={(e) => setDraft({ ...draft, primary: e.target.value ? Number(e.target.value) : '' })}>
                    <option value="">ללא</option>
                    {users.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
                    {draft.primary !== '' && !users.some((u) => u.id === draft.primary) && report.primary_assignee && (
                      <option value={report.primary_assignee.id}>{report.primary_assignee.full_name}</option>
                    )}
                  </select>
                </Field>
              <SearchableMultiSelect label="אחראים נוספים" options={userOptions}
                selectedIds={draft.extra.filter((id) => id !== draft.primary)}
                onChange={(ids) => setDraft({ ...draft, extra: ids })} placeholder="בחירת אחראים" emptyText="אין משתמשים" />
              <p className="text-xs text-gray-500 dark:text-gray-400">שינוי באחראים כאן יחול על מחזורים חדשים בלבד.</p>
            </div>
          </Card>
          <ActionBar label="שמירת העריכה">
            <button type="button" className={TEXT_BUTTON} disabled={busy}
              onClick={() => { setDraft(draftOf(report)); setError(null); setEditing(false) }}>ביטול</button>
            <button type="submit" className={PRIMARY_BUTTON} disabled={!dirty || !draftValid || busy}>
              {busy ? 'שומר…' : 'שמירת שינויים'}
            </button>
          </ActionBar>
        </form>
      ) : (
        <>
          <Card>
            <div className="space-y-4 px-5 py-4">
              <ReportPlace project={projectName} building={report.building?.name ?? null} />
              <div className="flex flex-wrap items-center gap-3">
                <StateBadge state={state} />
                {report.validity_color && <Validity color={report.validity_color} withLabel />}
              </div>
              {expired && (
                <div role="status" className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2.5 text-sm font-medium text-red-700 dark:bg-red-950/40 dark:text-red-300">
                  <AlertTriangle className="h-4 w-4 flex-shrink-0" aria-hidden />תוקף הדוח פג
                </div>
              )}
            </div>
            <Rows label="תאריכים ומחזוריות">
              <Row label="תאריך התחלה">{formatDate(current?.start_date ?? null)}</Row>
              <Row label="תאריך סיום">
                <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span className={expired ? 'font-semibold text-red-600 dark:text-red-400' : undefined}>
                    {current ? (current.end_date ? formatDate(current.end_date) : 'ללא תאריך סיום') : '—'}
                  </span>
                  {editable && report.lifecycle_state === 'active' && !stopped && (
                    <button type="button" className={LINK} disabled={busy} onClick={() => setDialog('stop')}>הפסקת מעקב</button>
                  )}
                </span>
              </Row>
              {stopped && (
                <Row label="המעקב הופסק">
                  {formatDateTime(report.tracking_stopped_at)}{report.tracking_stopped_by ? ` · ${report.tracking_stopped_by.full_name}` : ''}
                </Row>
              )}
              <Row label="מחזוריות">{periodicityLabel(report.periodicity)}</Row>
              <Row label="מחזור נוכחי">
                {current ? (
                  <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <button type="button" className={LINK} onClick={() => onCyclesView(current.id)}>מחזור {current.cycle_no}</button>
                    {editable && <button type="button" className={LINK} disabled={busy} onClick={() => setDialog('editCycle')}>עריכת המחזור</button>}
                  </span>
                ) : report.lifecycle_state === 'preparation' ? 'המחזור הראשון ייפתח בהשלמת ההגדרה' : '—'}
              </Row>
              <Row label="תזכורת (ימים)">{report.reminder_days ?? '—'}</Row>
            </Rows>
            <Rows label="אחראים">
              <Row label="אחראי ראשי"><People people={report.primary_assignee ? [report.primary_assignee] : []} /></Row>
              <Row label="אחראים נוספים"><People people={report.assignees} /></Row>
            </Rows>
            <Rows label="יצירת הדוח">
              <Row label="נוצר בתאריך">{formatDateTime(report.created_at)}</Row>
              <Row label="נוצר על ידי">{report.created_by?.full_name ?? '—'}</Row>
              {report.activated_at && <Row label="ההגדרה הושלמה">{formatDateTime(report.activated_at)}</Row>}
            </Rows>
          </Card>

          <Card title="פרטים">
            {report.description || report.details ? (
              <div className="space-y-4 whitespace-pre-wrap break-words px-5 py-4 text-[15px] text-gray-900 dark:text-white">
                {report.description && <p>{report.description}</p>}
                {report.details && <p>{report.details}</p>}
              </div>
            ) : <p className="px-5 py-4 text-sm text-gray-500 dark:text-gray-400">לא הוזנו פרטים.</p>}
          </Card>

          <Card title="היסטוריה" action={(
            <button type="button" className={LINK} aria-expanded={history !== null}
              onClick={() => (history === null ? loadHistory() : setHistory(null))}>{history === null ? 'הצגה' : 'הסתרה'}</button>
          )}>
            {history !== null && (history.length === 0 ? <p className="px-5 py-4 text-sm text-gray-500">אין רשומות.</p> : (
              <ol className="space-y-3 px-5 py-4">
                {history.map((h) => (
                  <li key={h.id} className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                    <span className="text-gray-900 dark:text-white">{HISTORY_LABELS[h.action] ?? h.action}</span>
                    <span className="text-xs text-gray-500 dark:text-gray-400">{h.user_name ?? 'מערכת'} · {formatDateTime(h.created_at)}</span>
                  </li>
                ))}
              </ol>
            ))}
          </Card>

          {canManage && !report.read_only && (
            <ActionBar label="פעולות על הדוח">
              {report.is_archived ? (
                <button type="button" className={PRIMARY_BUTTON} disabled={busy}
                  onClick={() => run(() => periodicReportsApi.restore(projectId, report.id), 'שחזור הדוח נכשל')}>
                  <ArchiveRestore className="h-4 w-4" />שחזור
                </button>
              ) : (
                <>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setEditing(true)}>
                      <Pencil className="h-4 w-4" />עריכה
                    </button>
                    <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('archive')}>
                      <Archive className="h-4 w-4" />העברה לארכיון
                    </button>
                    {report.lifecycle_state === 'preparation' && (
                      <button type="button" className={cn(TEXT_BUTTON, 'text-red-600 dark:text-red-400')} disabled={busy} onClick={() => setDialog('delete')}>
                        <Trash2 className="h-4 w-4" />מחיקה
                      </button>
                    )}
                  </div>
                  {report.lifecycle_state === 'preparation' && (
                    <button type="button" className={PRIMARY_BUTTON} disabled={busy} onClick={() => setDialog('setup')}>
                      <PlayCircle className="h-4 w-4" />השלמת הגדרה
                    </button>
                  )}
                  {report.lifecycle_state === 'active' && !stopped && (
                    <button type="button" className={PRIMARY_BUTTON} disabled={busy} onClick={() => setDialog('cycle')}>
                      <CalendarPlus className="h-4 w-4" />מחזור חדש
                    </button>
                  )}
                  {report.lifecycle_state === 'active' && stopped && (
                    <button type="button" className={PRIMARY_BUTTON} disabled={busy} onClick={() => setDialog('resume')}>
                      <RotateCcw className="h-4 w-4" />חידוש מעקב
                    </button>
                  )}
                </>
              )}
            </ActionBar>
          )}
        </>
      )}

      <CompleteSetupDialog isOpen={dialog === 'setup'} report={report} onClose={() => setDialog(null)} onDone={applied} />
      <NewCycleDialog isOpen={dialog === 'cycle'} report={report} onClose={() => setDialog(null)} onDone={applied} />
      <ResumeTrackingDialog isOpen={dialog === 'resume'} report={report} onClose={() => setDialog(null)} onDone={applied} />
      {cycleDialog}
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
    </PageShell>
  )
}
