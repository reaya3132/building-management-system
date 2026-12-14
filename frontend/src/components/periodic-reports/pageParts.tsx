import { Fragment, type ReactNode, type RefObject } from 'react'
import { ChevronLeft, ChevronRight, User } from 'lucide-react'
import { cn } from '../../lib/utils'
import type { RefUser } from '../../lib/periodicReportsApi'

/** Layout of the full pages of a report and of its cycles: one full-width sheet. */

export const LINK =
  'rounded text-sm font-semibold text-blue-600 hover:underline focus-visible:outline-none focus-visible:ring-2 ' +
  'focus-visible:ring-blue-500/40 disabled:opacity-50 dark:text-blue-400'

const PAD = 'px-5 sm:px-8'

export interface Crumb {
  label: string
  onClick: () => void
}

interface PageShellProps {
  headingRef: RefObject<HTMLHeadingElement>
  /** One step back, always the first thing on the page. */
  back: Crumb
  /** Every level above this page; each is one click away. */
  crumbs: Crumb[]
  title: string
  /** A small line above the title. */
  eyebrow?: string
  /** Beside the title: the state. */
  badges?: ReactNode
  /** Under the title: where the report belongs. */
  subtitle?: ReactNode
  actions?: ReactNode
  children: ReactNode
}

export function PageShell({ headingRef, back, crumbs, title, eyebrow, badges, subtitle, actions, children }: PageShellProps) {
  return (
    <div dir="rtl" className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <button type="button" onClick={back.onClick}
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white py-2 pl-4 pr-3 text-sm font-semibold text-gray-800 shadow-sm transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 dark:hover:bg-gray-700">
          <ChevronRight className="h-4 w-4" aria-hidden />{back.label}
        </button>
        <nav aria-label="ניווט" className="flex min-w-0 flex-wrap items-center gap-1.5 text-sm text-gray-500 dark:text-gray-400">
          {crumbs.map((c, i) => (
            <Fragment key={i}>
              <button type="button" onClick={c.onClick} className={cn(LINK, 'font-medium')}>{c.label}</button>
              <ChevronLeft className="h-3.5 w-3.5 flex-shrink-0" aria-hidden />
            </Fragment>
          ))}
          <span aria-current="page" className="truncate">{title}</span>
        </nav>
      </div>

      <article aria-label={title} className="rounded-2xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
        <header className={cn('flex flex-wrap items-start justify-between gap-x-8 gap-y-3 py-5', PAD)}>
          <div className="min-w-0">
            {eyebrow && <p className="mb-1 text-sm font-medium text-gray-500 dark:text-gray-400">{eyebrow}</p>}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <h1 ref={headingRef} tabIndex={-1} className="break-words text-2xl font-bold text-gray-900 outline-none dark:text-white">{title}</h1>
              {badges}
            </div>
            {subtitle && <div className="mt-2">{subtitle}</div>}
          </div>
          {actions}
        </header>
        {children}
      </article>
    </div>
  )
}

/** Messages between the header and the content. */
export function Notices({ children }: { children: ReactNode }) {
  return <div className={cn('space-y-3 pb-6', PAD)}>{children}</div>
}

export function Section({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  return (
    <section aria-label={title} className={cn('py-6', PAD)}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-base font-bold text-gray-900 dark:text-white">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}

/**
 * The details, label beside value: two columns that fill the sheet on a wide screen (read
 * down the right one, then the left one) and one column on a narrow one.
 */
export function Details({ children }: { children: ReactNode }) {
  return <div className="grid border-t border-gray-200 dark:border-gray-700 lg:grid-cols-2 lg:divide-x lg:divide-x-reverse lg:divide-gray-100 dark:lg:divide-gray-700">{children}</div>
}

export function Column({ label, children }: { label: string; children: ReactNode }) {
  return <dl aria-label={label} className="divide-y divide-gray-100 border-b border-gray-100 dark:divide-gray-700 dark:border-gray-700">{children}</dl>
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={cn('grid grid-cols-[7.5rem_minmax(0,1fr)] items-center gap-4 py-3 sm:grid-cols-[9rem_minmax(0,1fr)]', PAD)}>
      <dt className="text-sm text-gray-500 dark:text-gray-400">{label}</dt>
      <dd className="min-w-0 break-words text-[15px] font-medium text-gray-900 dark:text-white">{children}</dd>
    </div>
  )
}

export function People({ people }: { people: RefUser[] }) {
  if (people.length === 0) return <span className="font-normal text-gray-400">—</span>
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1.5">
      {people.map((u) => (
        <li key={u.id} className="flex items-center gap-1.5"><User className="h-4 w-4 flex-shrink-0 text-blue-500" aria-hidden />{u.full_name}</li>
      ))}
    </ul>
  )
}

/** The actions: the bottom edge of the sheet, always on screen while it scrolls. The negative
 *  offset cancels the padding of the app's scrolling <main> (p-4 lg:p-6), so nothing shows below. */
export function ActionBar({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="toolbar" aria-label={label}
      className={cn('sticky -bottom-4 z-10 lg:-bottom-6 flex flex-wrap items-center justify-between gap-2 rounded-b-2xl border-t border-gray-200 bg-white py-4 dark:border-gray-700 dark:bg-gray-800', PAD)}>
      {children}
    </div>
  )
}
