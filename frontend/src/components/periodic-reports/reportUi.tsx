import type { ReactNode } from 'react'
import { cn } from '../../lib/utils'
import { STATE_LABELS, type ReportState, type ValidityColor } from '../../lib/periodicReportsApi'

/** Shared building blocks of the reports module (kept local: no other module needs them). */

export const TH = 'text-right font-medium px-4 py-3 whitespace-nowrap'
export const TD = 'px-4 py-3 align-middle'
export const ICON_BUTTON =
  'p-2 rounded-lg text-gray-500 hover:text-gray-900 hover:bg-gray-100 dark:hover:text-white dark:hover:bg-gray-700 ' +
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 disabled:opacity-30 disabled:pointer-events-none'
export const TEXT_BUTTON =
  'inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium text-gray-700 dark:text-gray-200 ' +
  'border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 ' +
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 disabled:opacity-50 disabled:pointer-events-none'
export const PRIMARY_BUTTON =
  'inline-flex items-center gap-2 h-10 px-4 rounded-xl text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 ' +
  'shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 disabled:opacity-60'

const STATE_STYLES: Record<ReportState, string> = {
  preparation: 'bg-amber-50 text-amber-800 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-900',
  active: 'bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900',
  inactive: 'bg-gray-100 text-gray-600 ring-gray-200 dark:bg-gray-700 dark:text-gray-300 dark:ring-gray-600',
  archived: 'bg-slate-100 text-slate-500 ring-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:ring-slate-700',
}

export function StateBadge({ state }: { state: ReportState }) {
  return (
    <span className={cn('inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset', STATE_STYLES[state])}>
      {STATE_LABELS[state]}
    </span>
  )
}

const VALIDITY: Record<ValidityColor, { dot: string; label: string }> = {
  green: { dot: 'bg-emerald-500', label: 'בתוקף' },
  yellow: { dot: 'bg-amber-400', label: 'בחלון התזכורת' },
  red: { dot: 'bg-red-500', label: 'פג תוקף' },
  gray: { dot: 'bg-gray-300 dark:bg-gray-500', label: 'ללא מעקב תוקף' },
}

/** The validity colour as a dot with its meaning (colour is never the only cue). */
export function Validity({ color, withLabel = false }: { color: ValidityColor | null; withLabel?: boolean }) {
  if (!color) return <span className="text-gray-400">—</span>
  const v = VALIDITY[color]
  return (
    <span className="inline-flex items-center gap-1.5" title={v.label}>
      <span className={cn('w-2.5 h-2.5 rounded-full flex-shrink-0', v.dot)} aria-hidden />
      <span className={withLabel ? 'text-sm text-gray-700 dark:text-gray-300' : 'sr-only'}>{v.label}</span>
    </span>
  )
}

/** Two-option segmented switch (e.g. active / archive), as on the catalog page. */
export function Segmented<T extends string | boolean>({
  value, options, onChange, label,
}: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="flex rounded-lg bg-gray-100 dark:bg-gray-800 p-1 text-sm">
      {options.map((opt) => (
        <button key={String(opt.value)} type="button" aria-pressed={value === opt.value} onClick={() => onChange(opt.value)}
          className={cn('rounded-md px-3 py-1.5 font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40',
            value === opt.value ? 'bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-sm' : 'text-gray-600 dark:text-gray-300')}>
          {opt.label}
        </button>
      ))}
    </div>
  )
}

export function EmptyState({ icon, title, hint, action }: { icon: ReactNode; title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed border-gray-300 dark:border-gray-600 px-6 py-12 text-center">
      <span className="w-12 h-12 rounded-full bg-gray-100 dark:bg-gray-700 text-gray-500 dark:text-gray-300 flex items-center justify-center">
        {icon}
      </span>
      <h3 className="font-semibold text-gray-900 dark:text-white">{title}</h3>
      {hint && <p className="text-sm text-gray-500 dark:text-gray-400 max-w-sm">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function Alert({ message, onDismiss }: { message: string | null; onDismiss?: () => void }) {
  if (!message) return null
  return (
    <div role="alert" className="flex items-start justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
      <span>{message}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="text-red-500 hover:text-red-700" aria-label="סגירת ההודעה">✕</button>
      )}
    </div>
  )
}

export function RowSkeleton({ columns, rows = 3 }: { columns: number; rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, i) => (
        <tr key={i}><td colSpan={columns} className="px-4 py-4"><div className="h-4 rounded bg-gray-100 dark:bg-gray-700 animate-pulse" /></td></tr>
      ))}
    </>
  )
}

/** Building names on a secondary line under a title (never part of the name itself). */
export function BuildingsLine({ names, className }: { names: string[]; className?: string }) {
  if (names.length === 0) return null
  return <div className={cn('mt-0.5 text-[13px] text-gray-500 dark:text-gray-400 truncate', className)} title={names.join(', ')}>{names.join(', ')}</div>
}
