/**
 * Shared toolbar of the task screens (board, calendar, list, backlog, archive):
 * one row (a prominent primary action, then search, quiet secondary buttons and
 * one filter panel that also holds view settings) with a removable chip per
 * active filter, and secondary actions at the far end. Inside a page that
 * provides a ToolbarSlot, the row is rendered there (the page's sticky header).
 */
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Plus, Search, SlidersHorizontal, X, type LucideIcon } from 'lucide-react'
import { cn } from '../../lib/utils'

export interface ActiveFilter {
  key: string
  label: string
  onRemove: () => void
}

const CONTROL_BASE =
  'inline-flex items-center gap-2 h-9 px-3 rounded-lg border border-transparent text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50'
const CONTROL_IDLE =
  'text-gray-600 dark:text-gray-300 hover:bg-gray-200/60 dark:hover:bg-gray-700/60 hover:text-gray-900 dark:hover:text-white'

/** Class of a quiet secondary button (no frame until hovered); `active` marks an open or switched-on one. */
export function toolbarButtonClass(active = false): string {
  return cn(
    CONTROL_BASE,
    active
      ? 'bg-violet-100/80 dark:bg-violet-900/40 border-violet-200 dark:border-violet-800 text-violet-800 dark:text-violet-200'
      : CONTROL_IDLE,
  )
}

const FIELD_CLASS =
  'w-full h-9 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-900 dark:text-white px-3 text-sm focus:outline-none focus:ring-2 focus:ring-violet-500/40'

/** Where toolbars render: `undefined` = in place, `null` = the slot isn't mounted yet. */
const ToolbarSlotContext = createContext<HTMLElement | null | undefined>(undefined)
export const ToolbarSlot = ToolbarSlotContext.Provider

export function InToolbarSlot({ children }: { children: ReactNode }) {
  const slot = useContext(ToolbarSlotContext)
  if (slot === undefined) return <>{children}</>
  return slot ? createPortal(children, slot) : null
}

export function TaskToolbar({
  primary,
  children,
  secondary,
  filters = [],
}: {
  /** The screen's main action, first in the group. */
  primary?: ReactNode
  children?: ReactNode
  /** Less frequent actions, at the far end of the row. */
  secondary?: ReactNode
  filters?: ActiveFilter[]
}) {
  return (
    <InToolbarSlot>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex max-w-full flex-wrap items-center gap-1.5">
          {primary}
          {primary && children && <ToolbarDivider />}
          {children}
        </div>
        <ActiveFilterChips filters={filters} />
        {secondary && <div className="flex items-center gap-1.5 ms-auto">{secondary}</div>}
      </div>
    </InToolbarSlot>
  )
}

function ToolbarDivider() {
  return <span aria-hidden className="hidden sm:block w-px h-5 mx-1 bg-gray-300/70 dark:bg-gray-700" />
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
function ToolbarPopover({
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
          <span className="min-w-[1.25rem] rounded-full bg-violet-200 dark:bg-violet-800 text-violet-800 dark:text-violet-100 text-[11px] leading-5 text-center px-1">
            {badge}
          </span>
        )}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label={label}
          className="absolute start-0 top-full mt-2 z-30 w-72 max-w-[calc(100vw-2rem)] max-h-[70vh] overflow-y-auto space-y-4 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4 shadow-xl"
        >
          {children}
        </div>
      )}
    </div>
  )
}

/** The single filter button: filters first, then (optionally) view settings. */
export function FilterPanel({
  filters,
  children,
  view,
}: {
  filters: ActiveFilter[]
  children: ReactNode
  /** Settings of how tasks are shown; they don't count as active filters. */
  view?: ReactNode
}) {
  return (
    <ToolbarPopover label="סינון" icon={SlidersHorizontal} badge={filters.length}>
      {children}
      {filters.length > 0 && (
        <button
          type="button"
          onClick={() => filters.forEach((filter) => filter.onRemove())}
          className="block text-sm font-medium text-violet-700 dark:text-violet-300 hover:underline"
        >
          נקה את כל המסננים
        </button>
      )}
      {view && (
        <section aria-label="תצוגה" className="space-y-3 border-t border-gray-100 dark:border-gray-700 pt-3">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">תצוגה</h3>
          {view}
        </section>
      )}
    </ToolbarPopover>
  )
}

/** One-of-several choice inside the filter panel. */
export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: readonly { value: T; label: string }[]
  onChange: (value: T) => void
}) {
  return (
    <div className="space-y-1.5">
      <span className="block text-xs font-semibold text-gray-500 dark:text-gray-400">{label}</span>
      <div role="group" aria-label={label} className="flex rounded-lg bg-gray-100 dark:bg-gray-700/50 p-1">
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            aria-pressed={value === option.value}
            onClick={() => onChange(option.value)}
            className={cn(
              'flex-auto px-2 py-1.5 text-xs font-medium rounded-md transition-colors',
              value === option.value
                ? 'bg-white dark:bg-gray-800 text-violet-700 dark:text-violet-300 shadow-sm'
                : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white',
            )}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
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
