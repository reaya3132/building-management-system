/**
 * Shared toolbar of the task screens (board, calendar, list, backlog, archive):
 * view controls and search at the start, the primary action at the end, filters
 * collected in a panel, and a removable chip for every active filter.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Plus, Search, SlidersHorizontal, X, type LucideIcon } from 'lucide-react'
import { cn } from '../../lib/utils'

export interface ActiveFilter {
  key: string
  label: string
  onRemove: () => void
}

const CONTROL_BASE =
  'inline-flex items-center gap-2 h-9 px-3 rounded-lg border text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50'
const CONTROL_IDLE =
  'bg-white dark:bg-gray-800 border-gray-200 dark:border-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700/60'

/** Class of a secondary toolbar button; `active` marks an open or switched-on one. */
export function toolbarButtonClass(active = false): string {
  return cn(
    CONTROL_BASE,
    active
      ? 'bg-violet-50 dark:bg-violet-900/30 border-violet-300 dark:border-violet-700 text-violet-700 dark:text-violet-300'
      : CONTROL_IDLE,
  )
}

const FIELD_CLASS =
  'w-full h-9 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-900 dark:text-white px-3 text-sm focus:outline-none focus:ring-2 focus:ring-violet-500/40'

export function TaskToolbar({
  children,
  actions,
  filters = [],
}: {
  children?: ReactNode
  actions?: ReactNode
  filters?: ActiveFilter[]
}) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {children}
        {actions && <div className="flex flex-wrap items-center gap-2 ms-auto">{actions}</div>}
      </div>
      <ActiveFilterChips filters={filters} />
    </div>
  )
}

export function ActiveFilterChips({ filters }: { filters: ActiveFilter[] }) {
  if (filters.length === 0) return null
  return (
    <ul aria-label="מסננים פעילים" className="flex flex-wrap items-center gap-1.5">
      {filters.map((filter) => (
        <li
          key={filter.key}
          className="inline-flex items-center gap-1 rounded-full bg-violet-50 dark:bg-violet-900/30 text-violet-800 dark:text-violet-200 text-xs font-medium ps-3 pe-1 py-1"
        >
          {filter.label}
          <button
            type="button"
            onClick={filter.onRemove}
            aria-label={`הסר סינון: ${filter.label}`}
            className="p-0.5 rounded-full hover:bg-violet-200 dark:hover:bg-violet-800"
          >
            <X className="w-3 h-3" />
          </button>
        </li>
      ))}
    </ul>
  )
}

/** A button that opens a panel; closes on outside click or Escape. */
export function ToolbarPopover({
  label,
  icon: Icon,
  badge = 0,
  children,
}: {
  label: string
  icon: LucideIcon
  badge?: number
  children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const onMouseDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      buttonRef.current?.focus()
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((v) => !v)}
        className={toolbarButtonClass(open || badge > 0)}
      >
        <Icon className="w-4 h-4" />
        {label}
        {badge > 0 && (
          <span className="min-w-[1.25rem] rounded-full bg-violet-600 text-white text-[11px] leading-5 text-center px-1">
            {badge}
          </span>
        )}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label={label}
          className="absolute start-0 top-full mt-2 z-30 w-72 max-w-[calc(100vw-2rem)] space-y-4 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-xl"
        >
          {children}
        </div>
      )}
    </div>
  )
}

export function FilterPanel({ filters, children }: { filters: ActiveFilter[]; children: ReactNode }) {
  return (
    <ToolbarPopover label="סינון" icon={SlidersHorizontal} badge={filters.length}>
      {children}
      {filters.length > 0 && (
        <button
          type="button"
          onClick={() => filters.forEach((filter) => filter.onRemove())}
          className="w-full border-t border-gray-100 dark:border-gray-700 pt-3 text-sm font-medium text-violet-700 dark:text-violet-300 hover:underline"
        >
          נקה את כל המסננים
        </button>
      )}
    </ToolbarPopover>
  )
}

export function FilterField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className="block text-xs font-semibold text-gray-500 dark:text-gray-400">{label}</span>
      {children}
    </label>
  )
}

export function FilterSelect(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={FIELD_CLASS} />
}

export function FilterDateInput(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} type="date" className={FIELD_CLASS} />
}

export function FilterCheckbox({
  label,
  checked,
  onChange,
}: {
  label: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300 cursor-pointer">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="w-4 h-4 accent-violet-600"
      />
      {label}
    </label>
  )
}

export function ToolbarSearch({
  value,
  onChange,
  placeholder,
  id,
}: {
  value: string
  onChange: (value: string) => void
  placeholder: string
  id: string
}) {
  return (
    <div className="relative w-full sm:w-60">
      <Search className="absolute start-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400 pointer-events-none" />
      <input
        id={id}
        name={id}
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className={cn(FIELD_CLASS, 'ps-9 pe-8')}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange('')}
          aria-label="נקה חיפוש"
          className="absolute end-2 top-1/2 -translate-y-1/2 p-0.5 rounded-full text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      )}
    </div>
  )
}

export function PrimaryActionButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-2 h-9 px-4 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-medium shadow-sm transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50"
    >
      <Plus className="w-4 h-4" />
      {label}
    </button>
  )
}
