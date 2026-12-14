import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Archive, ArchiveRestore, CalendarPlus, CheckCircle2, Lock, Pencil, PlayCircle, RotateCcw, Trash2,
} from 'lucide-react'
import ConfirmationModal from '../ConfirmationModal'
import EntityDocuments, { type EntityDocumentsHandle } from '../documents/EntityDocuments'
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
  type CycleInput,
  type PeriodicityUnit,
  type PeriodicReport,
  type ReportCycle,
  type ReportInput,
} from '../../lib/periodicReportsApi'
import { Alert, CyclesButton, MissingDocumentBadge, PRIMARY_BUTTON, ReportPlace, StateBadge, TEXT_BUTTON, Validity } from './reportUi'
import { ActionBar, Column, Details, LINK, Notices, PageShell, People, Row, Section } from './pageParts'
import { CycleDetails, CyclesTable, cycleTitle } from './CycleViews'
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
  /** Of the current cycle; empty when there is none. */
  startDate: string
  endDate: string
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
    startDate: r.current_cycle?.start_date ?? '',
    endDate: r.current_cycle?.end_date ?? '',
  }
}

/** The changed dates of the current cycle. Only a cycle that has an end date can change it. */
function dateChanges(r: PeriodicReport, d: Draft): CycleInput {
  const cycle = r.current_cycle
  const out: CycleInput = {}
  if (!cycle) return out
  if ((d.startDate || null) !== cycle.start_date) out.start_date = d.startDate || null
  if (cycle.end_date !== null && d.endDate !== cycle.end_date) out.end_date = d.endDate || null
  return out
}

/** Why the dates cannot be saved, or null (the server checks the same rules). */
function datesProblem(r: PeriodicReport, d: Draft): string | null {
  const cycle = r.current_cycle
  if (!cycle) return null
  if (cycle.periodicity !== null && !d.startDate) return 'יש להזין תאריך התחלה.'
  if (cycle.end_date !== null && !d.endDate) return 'יש להזין תאריך סיום. רק הפסקת מעקב מסירה אותו.'
  if (d.startDate && d.endDate && d.endDate < d.startDate) return 'תאריך הסיום אינו יכול להיות לפני תאריך ההתחלה.'
  return null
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
  const [draft, setDraft] = useState<Draft | null>(null)
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<DialogName>(null)
  /** The approval was just renewed: say so, and mark the new dates. */
  const [renewed, setRenewed] = useState(false)
  const renewedRef = useRef<HTMLDivElement>(null)
  const documentsRef = useRef<EntityDocumentsHandle>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [r, c] = await Promise.all([periodicReportsApi.get(projectId, reportId), periodicReportsApi.cycles(projectId, reportId)])
      setReport(r)
      setDraft(draftOf(r))
      setCycles(c)
      setError(null)
    } catch (err) {
      setError(reportsErrorMessage(err, 'טעינת הדוח נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [projectId, reportId])

  useEffect(() => { load() }, [load])
  useEffect(() => { headingRef.current?.focus() }, [reportId, cyclesView, loading])
  useEffect(() => { setRenewed(false) }, [cyclesView])
  // The button is at the bottom of the page and the message at its top: bring it into view.
  useEffect(() => { if (renewed && dialog === null) renewedRef.current?.focus() }, [renewed, dialog])

  /** After a change: show the server's report, refresh cycles and the folder list. */
  const applied = async (r: PeriodicReport) => {
    setReport(r)
    setDraft(draftOf(r))
    setEditing(false)
    setRenewed(false)
    setCycles(await periodicReportsApi.cycles(projectId, reportId).catch(() => cycles))
    onChanged()
  }

  const approvalRenewed = async (r: PeriodicReport) => {
    await applied(r)
    setRenewed(true)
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

  /** The documents on the page: a past cycle on its own page, otherwise the current one. */
  const documentsCycleId = typeof cyclesView === 'number' ? cyclesView : report?.current_cycle?.id ?? null
  const documentsSource = useMemo(
    () => (documentsCycleId === null ? null : periodicReportsApi.cycleDocuments(projectId, reportId, documentsCycleId)),
    [projectId, reportId, documentsCycleId])
  /** Counts and the missing-document mark come from the server; nothing else on the page changes. */
  const documentsChanged = async () => {
    onChanged()
    const [r, c] = await Promise.all([periodicReportsApi.get(projectId, reportId), periodicReportsApi.cycles(projectId, reportId)])
      .catch(() => [null, null] as const)
    if (r) setReport(r)
    if (c) setCycles(c)
  }

  const toList = { label: 'חזרה לרשימה', onClick: onClose }
  const toProject = { label: projectName ?? 'הפרויקט', onClick: onOpenProject }

  if (!report || !draft) {
    return (
      <PageShell headingRef={headingRef} back={toList} crumbs={[toProject]} title={loading ? 'טוען…' : 'הדוח'}>
        <Notices>
        {loading ? <div className="space-y-3">{[0, 1, 2].map((i) => <div key={i} className="h-16 rounded-xl bg-gray-100 dark:bg-gray-700 animate-pulse" />)}</div>
          : <Alert message={error} />}
        </Notices>
      </PageShell>
    )
  }

  const state = reportState(report)
  const expired = report.validity_color === 'red'
  const editable = canManage && !report.read_only && !report.is_archived
  const stopped = report.tracking_stopped_at !== null
  const current = report.current_cycle
  const pending = changes(report, draft)
  const pendingDates = dateChanges(report, draft)
  const datesError = datesProblem(report, draft)
  const dirty = Object.keys(pending).length > 0 || Object.keys(pendingDates).length > 0
  const draftValid = datesError === null && draft.name.trim() !== '' && (report.lifecycle_state !== 'active' || draft.periodicityValue !== '')

  /** The dates belong to the cycle and the rest to the report: two requests. When the second is
   *  refused, the page takes over what was saved and keeps the rest of the form for another try. */
  const saveDetails = () => run(async () => {
    if (current && Object.keys(pendingDates).length > 0) {
      await periodicReportsApi.updateCycle(projectId, report.id, current.id, pendingDates)
      if (Object.keys(pending).length === 0) return periodicReportsApi.get(projectId, report.id)
      setReport({ ...report, current_cycle: { ...current, ...pendingDates } })
    }
    return periodicReportsApi.update(projectId, report.id, pending)
  }, 'שמירת הפרטים נכשלה')
  const toReport = { label: 'חזרה לדוח', onClick: () => onCyclesView(null) }
  const reportCrumbs = [toProject, { label: report.name, onClick: () => onCyclesView(null) }]
  const place = <ReportPlace project={projectName} building={report.building?.name ?? null} />
  const notices = (report.read_only || report.is_archived || error) && (
    <Notices>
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
    </Notices>
  )
  const documents = (missing: boolean) => documentsSource && (
    <EntityDocuments ref={documentsRef} source={documentsSource} canChange={editable} missing={missing}
      onChanged={() => void documentsChanged()} errorMessage={reportsErrorMessage}
      className="border-t border-gray-200 px-5 py-5 dark:border-gray-700 sm:px-8" />
  )
  const cycleDialog = current && (
    <CycleEditDialog isOpen={dialog === 'editCycle'} report={report} cycle={current} users={users}
      onClose={() => setDialog(null)} onDone={applied} />
  )

  if (cyclesView === 'all') {
    return (
      <PageShell headingRef={headingRef} back={toReport} crumbs={reportCrumbs} title="כל המחזורים" eyebrow={report.name} subtitle={place}>
        <Notices><CyclesTable reportName={report.name} cycles={cycles} onOpen={onCyclesView} /></Notices>
      </PageShell>
    )
  }

  if (cyclesView !== null) {
    const cycle = cycles.find((c) => c.id === cyclesView)
    return (
      <PageShell headingRef={headingRef} back={toReport}
        crumbs={[...reportCrumbs, { label: 'כל המחזורים', onClick: () => onCyclesView('all') }]}
        title={cycle ? cycleTitle(cycle.cycle_no, report.name) : 'המחזור לא נמצא'} subtitle={place}
        badges={cycle && (
          <span className="flex flex-wrap items-center gap-3">
            <span className={cn('rounded-full px-3 py-1 text-sm font-medium', cycle.is_current
              ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300'
              : 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300')}>
              {cycle.is_current ? 'נוכחי' : 'קודם'}
            </span>
            {cycle.missing_document && <MissingDocumentBadge />}
          </span>
        )}>
        {notices}
        {cycle && <CycleDetails cycle={cycle} />}
        {cycle && documents(cycle.missing_document)}
        {cycle?.is_current && editable && (
          <ActionBar label="פעולות על המחזור">
            <button type="button" className={TEXT_BUTTON} disabled={busy} onClick={() => setDialog('editCycle')}>
              <Pencil className="h-4 w-4" />עריכה
            </button>
          </ActionBar>
        )}
        {cycleDialog}
      </PageShell>
    )
  }

  return (
    <PageShell headingRef={headingRef} back={toList} crumbs={[toProject]} title={report.name} eyebrow={report.report_type.name}
      subtitle={place}
      badges={(
        <span className="flex flex-wrap items-center gap-3">
          <StateBadge state={state} />
          {report.validity_color && !expired && <Validity color={report.validity_color} withLabel />}
          {expired && <span className="rounded-full bg-red-600 px-3 py-0.5 text-sm font-semibold text-white">תוקף הדוח פג</span>}
          {report.missing_document && <MissingDocumentBadge />}
        </span>
      )}
      actions={!editing && <CyclesButton count={cycles.length} missingPast={report.past_cycles_missing_documents} reportName={report.name} onClick={() => onCyclesView('all')} />}>
      {renewed && current && (
        <Notices>
          <div ref={renewedRef} role="status" tabIndex={-1}
            className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-emerald-900 outline-none dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
            <CheckCircle2 className="h-6 w-6 flex-shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="font-bold">האישור חודש</p>
              <p className="text-sm">
                נפתח {cycleTitle(current.cycle_no, report.name)}, מתאריך {formatDate(current.start_date)}
                {current.end_date ? ` עד ${formatDate(current.end_date)}` : ''}. האישור הקודם נשמר ברשימת המחזורים.
              </p>
            </div>
            {editable && current.document_count === 0 && (
              <button type="button" className={LINK} onClick={() => documentsRef.current?.pickFiles()}>צירוף מסמך</button>
            )}
            <button type="button" className={LINK} onClick={() => onCyclesView('all')}>לכל המחזורים</button>
            <button type="button" className={LINK} onClick={() => setRenewed(false)}>סגירה</button>
          </div>
        </Notices>
      )}
      {notices}
      {editing && editable ? (
        <form onSubmit={(e) => { e.preventDefault(); if (dirty && draftValid && !busy) saveDetails() }}>
          <Section title="עריכת הדוח">
            <div className="grid gap-x-10 gap-y-4 lg:grid-cols-2">
              <div className="space-y-4">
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
              </div>
              <div className="space-y-4">
                {current ? (
                  <div>
                    <div className="grid grid-cols-2 gap-3">
                      <Field label="תאריך התחלה" required={current.periodicity !== null}>
                        <input type="date" className={FIELD_CLASS} value={draft.startDate}
                          onChange={(e) => setDraft({ ...draft, startDate: e.target.value })} />
                      </Field>
                      <Field label="תאריך סיום" required={current.end_date !== null}>
                        <input type="date" className={FIELD_CLASS} value={draft.endDate} min={draft.startDate || undefined}
                          disabled={current.end_date === null} onChange={(e) => setDraft({ ...draft, endDate: e.target.value })} />
                      </Field>
                    </div>
                    {datesError ? <p role="alert" className="mt-1.5 text-xs font-medium text-red-600 dark:text-red-400">{datesError}</p>
                      : current.end_date === null && (
                        <p className="mt-1.5 text-xs text-gray-500 dark:text-gray-400">
                          {stopped ? 'המעקב הופסק. תאריך סיום נקבע דרך חידוש מעקב.' : 'לדוח ללא מחזוריות אין תאריך סיום.'}
                        </p>
                      )}
                  </div>
                ) : (
                  <p className="text-sm text-gray-500 dark:text-gray-400">תאריכי ההתחלה והסיום ייקבעו בהשלמת ההגדרה.</p>
                )}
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
                  <p className="-mt-2 text-xs text-gray-500 dark:text-gray-400">שינוי המחזוריות יחול מחידוש האישור הבא.</p>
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
                <p className="text-xs text-gray-500 dark:text-gray-400">שינוי באחראים כאן יחול מחידוש האישור הבא.</p>
              </div>
            </div>
          </Section>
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
          <Details>
            <Column label="תוקף">
              <Row label="תאריך התחלה">{formatDate(current?.start_date ?? null)}</Row>
              <Row label="תאריך סיום">
                <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span className={expired ? 'font-bold text-red-600 dark:text-red-400' : undefined}>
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
                  <button type="button" className={cn(LINK, 'text-right text-[15px]')} onClick={() => onCyclesView(current.id)}>{cycleTitle(current.cycle_no, report.name)}</button>
                ) : report.lifecycle_state === 'preparation' ? 'ייפתח בהשלמת ההגדרה' : '—'}
              </Row>
            </Column>
            <Column label="אחראים ויצירה">
              <Row label="אחראי ראשי"><People people={report.primary_assignee ? [report.primary_assignee] : []} /></Row>
              <Row label="אחראים נוספים"><People people={report.assignees} /></Row>
              <Row label="תזכורת">{report.reminder_days ? `${report.reminder_days} ימים לפני הסיום` : 'ללא'}</Row>
              <Row label="נוצר">{formatDateTime(report.created_at)}{report.created_by ? ` · ${report.created_by.full_name}` : ''}</Row>
            </Column>
          </Details>
          {(report.description || report.details) && (
            <dl aria-label="תיאור" className="divide-y divide-gray-100 dark:divide-gray-700">
              {report.description && <Row label="תיאור"><span className="whitespace-pre-wrap font-normal leading-relaxed">{report.description}</span></Row>}
              {report.details && <Row label="פרטים נוספים"><span className="whitespace-pre-wrap font-normal leading-relaxed">{report.details}</span></Row>}
            </dl>
          )}
          {documents(report.missing_document)}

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
                      <CalendarPlus className="h-4 w-4" />חידוש אישור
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
      <NewCycleDialog isOpen={dialog === 'cycle'} report={report} onClose={() => setDialog(null)} onDone={approvalRenewed} />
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
