import { ChevronLeft } from 'lucide-react'
import { cn } from '../../lib/utils'
import { formatDate, formatDateTime, periodicityLabel, type ReportCycle } from '../../lib/periodicReportsApi'
import { Column, Details, LINK, People, Row } from './pageParts'
import { MissingDocumentIcon, TD, TH } from './reportUi'

/** How a cycle is named everywhere: its number, then the report's name ("2. בדיקת מעלית"). */
export function cycleTitle(cycleNo: number, reportName: string): string {
  return `${cycleNo}. ${reportName}`
}

/** Cycles of a report, newest first. A row opens the cycle's own page. */
export function CyclesTable({ reportName, cycles, onOpen }: {
  reportName: string; cycles: ReportCycle[]; onOpen: (cycleId: number) => void
}) {
  if (cycles.length === 0) return <p className="text-sm text-gray-500 dark:text-gray-400">אין עדיין מחזורים.</p>
  return (
    <div className="overflow-x-auto rounded-xl border border-gray-200 dark:border-gray-700">
      <table className="w-full text-sm">
        <thead className="bg-gray-50 text-gray-500 dark:bg-gray-900/40 dark:text-gray-400">
          <tr>
            <th className={TH}>דוח</th>
            <th className={TH}>תאריך התחלה</th>
            <th className={TH}>תאריך סיום</th>
            <th className={TH}>מחזוריות</th>
            <th className={TH}>אחראי</th>
            <th className={TH}><span className="sr-only">פתיחה</span></th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
          {cycles.map((c) => (
            <tr key={c.id} onClick={() => onOpen(c.id)} className="cursor-pointer hover:bg-blue-50/50 dark:hover:bg-gray-700/40">
              <td className={TD}>
                <button type="button" onClick={(e) => { e.stopPropagation(); onOpen(c.id) }} className={cn(LINK, 'text-right')}>
                  {cycleTitle(c.cycle_no, reportName)}
                </button>
                {c.missing_document && <span className="mr-1.5 inline-flex align-middle"><MissingDocumentIcon /></span>}
                {c.is_current && (
                  <span className="mr-2 whitespace-nowrap rounded-full bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700 dark:bg-blue-950/40 dark:text-blue-300">נוכחי</span>
                )}
              </td>
              <td className={cn(TD, 'tabular-nums')}>{formatDate(c.start_date)}</td>
              <td className={cn(TD, 'tabular-nums')}>{c.end_date ? formatDate(c.end_date) : 'ללא'}</td>
              <td className={TD}>{periodicityLabel(c.periodicity)}</td>
              <td className={TD}>
                {c.primary_assignee?.full_name ?? '—'}
                {c.assignees.length > 0 && <span className="text-gray-500"> +{c.assignees.length}</span>}
              </td>
              <td className={cn(TD, 'text-left')}><ChevronLeft className="inline h-4 w-4 text-gray-400" aria-hidden /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** One cycle with everything kept on it (its own copy of the periodicity and assignees). */
export function CycleDetails({ cycle }: { cycle: ReportCycle }) {
  return (
    <Details>
      <Column label="תוקף">
        <Row label="תאריך התחלה">{formatDate(cycle.start_date)}</Row>
        <Row label="תאריך סיום">{cycle.end_date ? formatDate(cycle.end_date) : 'ללא תאריך סיום'}</Row>
        <Row label="מחזוריות">{periodicityLabel(cycle.periodicity)}</Row>
      </Column>
      <Column label="אחראים ופתיחה">
        <Row label="אחראי ראשי"><People people={cycle.primary_assignee ? [cycle.primary_assignee] : []} /></Row>
        <Row label="אחראים נוספים"><People people={cycle.assignees} /></Row>
        <Row label="נפתח">{formatDateTime(cycle.created_at)}{cycle.created_by ? ` · ${cycle.created_by.full_name}` : ''}</Row>
      </Column>
    </Details>
  )
}
