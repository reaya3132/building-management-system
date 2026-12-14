import type { ReactNode, RefObject } from 'react'
import { ChevronRight, User } from 'lucide-react'
import { cn } from '../../lib/utils'
import type { RefUser } from '../../lib/periodicReportsApi'

/** Layout of the full pages of a report and of its cycles. */

export const LINK =
  'rounded text-sm font-semibold text-blue-600 hover:underline focus-visible:outline-none focus-visible:ring-2 ' +
  'focus-visible:ring-blue-500/40 disabled:opacity-50 dark:text-blue-400'

interface PageShellProps {
  headingRef: RefObject<HTMLHeadingElement>
  title: string
  /** A small line above the title. */
  eyebrow?: string
  aside?: ReactNode
  back: { label: string; onClick: () => void }
  projectName?: string
  onOpenProject: () => void
  children: ReactNode
}

export function PageShell({ headingRef, title, eyebrow, aside, back, projectName, onOpenProject, children }: PageShellProps) {
  return (
    <article dir="rtl" aria-label={title} className="mx-auto max-w-6xl space-y-5">
      <header>
        <nav aria-label="ניווט" className="mb-4 flex flex-wrap items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
          <button type="button" onClick={back.onClick} className={cn(LINK, 'inline-flex items-center gap-1')}>
            <ChevronRight className="h-4 w-4" aria-hidden />{back.label}
          </button>
          {projectName && (
            <>
              <span aria-hidden>·</span>
              <button type="button" onClick={onOpenProject} className={LINK}>{projectName}</button>
            </>
          )}
        </nav>
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            {eyebrow && <p className="text-sm text-gray-500 dark:text-gray-400">{eyebrow}</p>}
            <h1 ref={headingRef} tabIndex={-1} className="break-words text-2xl font-bold text-gray-900 outline-none dark:text-white">{title}</h1>
          </div>
          {aside}
        </div>
      </header>
      {children}
    </article>
  )
}

/** A block of the page, with or without a title. */
export function Card({ title, action, children }: { title?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
      {title && (
        <div className="flex items-center justify-between gap-2 border-b border-gray-100 px-5 py-3.5 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">{title}</h2>
          {action}
        </div>
      )}
      {children}
    </section>
  )
}

/** Label / value rows of one subject; a line separates it from the block above. */
export function Rows({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <dl aria-label={label} className="space-y-4 border-t border-gray-100 px-5 py-4 first:border-t-0 dark:border-gray-700">{children}</dl>
  )
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_minmax(0,1fr)] items-baseline gap-4 sm:grid-cols-[11rem_minmax(0,1fr)]">
      <dt className="text-sm text-gray-500 dark:text-gray-400">{label}</dt>
      <dd className="min-w-0 break-words text-[15px] text-gray-900 dark:text-white">{children}</dd>
    </div>
  )
}

export function People({ people }: { people: RefUser[] }) {
  if (people.length === 0) return <>—</>
  return (
    <ul className="space-y-1.5">
      {people.map((u) => (
        <li key={u.id} className="flex items-center gap-2"><User className="h-4 w-4 text-blue-500" aria-hidden />{u.full_name}</li>
      ))}
    </ul>
  )
}

/** The actions of the page, always in reach at the bottom of the screen. */
export function ActionBar({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="toolbar" aria-label={label}
      className="sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-gray-200 bg-white px-4 py-3 shadow-lg dark:border-gray-700 dark:bg-gray-800">
      {children}
    </div>
  )
}
