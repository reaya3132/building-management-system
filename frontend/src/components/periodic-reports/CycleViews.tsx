import { ChevronLeft } from 'lucide-react'
import { cn } from '../../lib/utils'
import {
  formatDate,
  formatDateTime,
  periodicityLabel,
  type PeriodicReport,
  type ReportCycle,
} from '../../lib/periodicReportsApi'
import { Card, LINK, People, Row, Rows } from './pageParts'
import { ReportPlace, TD, TH } from './reportUi'

interface ReportProps {
  report: PeriodicReport
  projectName?: string
}

/** Every cycle of a report, newest first. A row opens the cycle's own page. */
export function CyclesView({ report, projectName, cycles, onOpen }: ReportProps & {
  cycles: ReportCycle[]; onOpen: (cycleId: number) => void
}) {
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 px-5 py-4 dark:border-gray-700">
        <div className="text-lg font-semibold text-gray-900 dark:text-white">{report.name}</div>
        <ReportPlace project={projectName} building={report.building?.name ?? null} />
      </div>
      {cycles.length === 0 ? <p className="px-5 py-6 text-sm text-gray-500 dark:text-gray-400">אין עדיין מחזורים.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500 dark:bg-gray-900/40 dark:text-gray-400">
              <tr>
                <th className={TH}>מחזור</th>
                <th className={TH}>תאריך התחלה</th>
                <th className={TH}>תאריך סיום</th>
                <th className={TH}>מחזוריות</th>
                <th className={TH}>אחראי</th>
                <th className={TH}><span className="sr-only">פתיחה</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {cycles.map((c) => (
                <tr key={c.id} onClick={() => onOpen(c.id)}
                  className={cn('cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700/40', c.is_current && 'bg-blue-50/40 dark:bg-blue-950/20')}>
                  <td className={cn(TD, 'whitespace-nowrap')}>
                    <button type="button" onClick={(e) => { e.stopPropagation(); onOpen(c.id) }} className={LINK}>מחזור {c.cycle_no}</button>
                    {c.is_current && <span className="mr-2 text-xs text-blue-700 dark:text-blue-300">נוכחי</span>}
                  </td>
                  <td className={TD}>{formatDate(c.start_date)}</td>
                  <td className={TD}>{c.end_date ? formatDate(c.end_date) : 'ללא'}</td>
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
      )}
    </Card>
  )
}

/** One cycle with everything kept on it (its own copy of the periodicity and assignees). */
export function CycleView({ report, projectName, cycle, onOpenReport }: ReportProps & {
  cycle: ReportCycle; onOpenReport: () => void
}) {
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 py-4">
        <div>
          <button type="button" className={cn(LINK, 'text-base')} onClick={onOpenReport}>{report.name}</button>
          <div className="mt-2"><ReportPlace project={projectName} building={report.building?.name ?? null} /></div>
        </div>
        <span className={cn('rounded-full px-3 py-1 text-sm font-medium', cycle.is_current
          ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300'
          : 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300')}>
          {cycle.is_current ? 'מחזור נוכחי' : 'מחזור קודם'}
        </span>
      </div>
      <Rows label="תאריכים ומחזוריות">
        <Row label="תאריך התחלה">{formatDate(cycle.start_date)}</Row>
        <Row label="תאריך סיום">{cycle.end_date ? formatDate(cycle.end_date) : 'ללא תאריך סיום'}</Row>
        <Row label="מחזוריות">{periodicityLabel(cycle.periodicity)}</Row>
      </Rows>
      <Rows label="אחראים">
        <Row label="אחראי ראשי"><People people={cycle.primary_assignee ? [cycle.primary_assignee] : []} /></Row>
        <Row label="אחראים נוספים"><People people={cycle.assignees} /></Row>
      </Rows>
      <Rows label="פתיחת המחזור">
        <Row label="נפתח בתאריך">{formatDateTime(cycle.created_at)}</Row>
        <Row label="נפתח על ידי">{cycle.created_by?.full_name ?? '—'}</Row>
      </Rows>
    </Card>
  )
}
