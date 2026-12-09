import { useCallback, useEffect, useState } from 'react'
import {
  Archive, ArchiveRestore, ArrowDown, ArrowUp, CalendarCheck, FileText, FolderPlus, Layers, ListChecks, Pencil, Plus,
  type LucideIcon,
} from 'lucide-react'
import api from '../lib/api'
import { cn } from '../lib/utils'
import {
  catalogErrorMessage,
  reportCatalogApi,
  type ChecklistItem,
  type ChecklistItemInput,
  type ChecklistType,
} from '../lib/reportCatalogApi'
import type { UserForTask } from './TaskCalendar'
import ChecklistItemModal from '../components/report-catalog/ChecklistItemModal'

/**
 * Checklist catalog (צ'קליסטים): the user picks a module (each with its own color and
 * its own permission), then one of its checklist types, as defined in the server
 * code. The server returns only the modules the user may view and, per type,
 * whether the user may manage it; it enforces every rule, the page only mirrors them.
 */

/** Tailwind classes per module color name (full strings, so the build keeps them). */
const PALETTE: Record<string, {
  card: string; cardActive: string; icon: string; tab: string; badge: string; button: string; soft: string
}> = {
  blue: {
    card: 'hover:border-blue-300', cardActive: 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-50/60 dark:bg-blue-950/30',
    icon: 'bg-blue-100 text-blue-700 dark:bg-blue-900/50 dark:text-blue-300', tab: 'border-blue-600 text-blue-700 dark:text-blue-300',
    badge: 'bg-blue-100 text-blue-700 dark:bg-blue-900/50 dark:text-blue-300', button: 'bg-blue-600 hover:bg-blue-700 text-white',
    soft: 'bg-blue-50 text-blue-600 dark:bg-blue-950/40 dark:text-blue-300',
  },
  teal: {
    card: 'hover:border-teal-300', cardActive: 'border-teal-500 ring-2 ring-teal-500/20 bg-teal-50/60 dark:bg-teal-950/30',
    icon: 'bg-teal-100 text-teal-700 dark:bg-teal-900/50 dark:text-teal-300', tab: 'border-teal-600 text-teal-700 dark:text-teal-300',
    badge: 'bg-teal-100 text-teal-700 dark:bg-teal-900/50 dark:text-teal-300', button: 'bg-teal-600 hover:bg-teal-700 text-white',
    soft: 'bg-teal-50 text-teal-600 dark:bg-teal-950/40 dark:text-teal-300',
  },
  violet: {
    card: 'hover:border-violet-300', cardActive: 'border-violet-500 ring-2 ring-violet-500/20 bg-violet-50/60 dark:bg-violet-950/30',
    icon: 'bg-violet-100 text-violet-700 dark:bg-violet-900/50 dark:text-violet-300', tab: 'border-violet-600 text-violet-700 dark:text-violet-300',
    badge: 'bg-violet-100 text-violet-700 dark:bg-violet-900/50 dark:text-violet-300', button: 'bg-violet-600 hover:bg-violet-700 text-white',
    soft: 'bg-violet-50 text-violet-600 dark:bg-violet-950/40 dark:text-violet-300',
  },
  amber: {
    card: 'hover:border-amber-300', cardActive: 'border-amber-500 ring-2 ring-amber-500/20 bg-amber-50/60 dark:bg-amber-950/30',
    icon: 'bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300', tab: 'border-amber-600 text-amber-800 dark:text-amber-300',
    badge: 'bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300', button: 'bg-amber-600 hover:bg-amber-700 text-white',
    soft: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  },
  rose: {
    card: 'hover:border-rose-300', cardActive: 'border-rose-500 ring-2 ring-rose-500/20 bg-rose-50/60 dark:bg-rose-950/30',
    icon: 'bg-rose-100 text-rose-700 dark:bg-rose-900/50 dark:text-rose-300', tab: 'border-rose-600 text-rose-700 dark:text-rose-300',
    badge: 'bg-rose-100 text-rose-700 dark:bg-rose-900/50 dark:text-rose-300', button: 'bg-rose-600 hover:bg-rose-700 text-white',
    soft: 'bg-rose-50 text-rose-600 dark:bg-rose-950/40 dark:text-rose-300',
  },
}

/** Icon per module key; an unknown module gets a generic one. */
const MODULE_ICONS: Record<string, LucideIcon> = { reports: FileText, tasks: CalendarCheck }

const TH = 'text-right font-medium px-4 py-3 whitespace-nowrap'
const TD = 'px-4 py-3.5 align-middle'
const ICON_BUTTON = 'p-2 rounded-lg text-gray-500 hover:text-gray-900 hover:bg-gray-100 dark:hover:text-white dark:hover:bg-gray-700 disabled:opacity-30 disabled:pointer-events-none'

interface ModuleGroup { module: string; label: string; color: string; moduleTypes: ChecklistType[] }

function initials(name: string): string {
  const parts = name.trim().split(/\s+/)
  return parts.length > 1 ? `${parts[0][0]}${parts[1][0]}` : name.slice(0, 2)
}

export default function ReportCatalog() {
  const [types, setTypes] = useState<ChecklistType[]>([])
  const [activeKey, setActiveKey] = useState<string | null>(null)
  const [showArchived, setShowArchived] = useState(false)
  const [items, setItems] = useState<ChecklistItem[]>([])
  const [users, setUsers] = useState<UserForTask[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [editing, setEditing] = useState<ChecklistItem | 'new' | null>(null)
  // Items the active type links to (e.g. every folder type, for the report type form).
  const [linkTargets, setLinkTargets] = useState<ChecklistItem[]>([])

  const activeType = types.find((t) => t.key === activeKey) ?? null
  const canManage = activeType?.can_manage ?? false
  const manageAny = types.some((t) => t.can_manage)

  // Types grouped by module, in the server's order.
  const modules = types.reduce<ModuleGroup[]>((groups, t) => {
    const group = groups.find((g) => g.module === t.module)
    if (group) group.moduleTypes.push(t)
    else groups.push({ module: t.module, label: t.module_label, color: t.module_color, moduleTypes: [t] })
    return groups
  }, [])
  const activeModule = modules.find((m) => m.module === activeType?.module) ?? null
  // The links column: a report type's folder types, or a folder type's report types.
  const linkTargetType = types.find((t) => t.key === activeType?.links_to) ?? null
  const linkingType = types.find((t) => t.links_to === activeType?.key) ?? null
  const linkColumnLabel = linkTargetType?.plural_label ?? linkingType?.plural_label ?? null
  const colors = PALETTE[activeModule?.color ?? 'blue'] ?? PALETTE.blue

  useEffect(() => {
    reportCatalogApi.types()
      .then((list) => { setTypes(list); setActiveKey((k) => k ?? list[0]?.key ?? null) })
      .catch((err) => { setError(catalogErrorMessage(err, 'טעינת סוגי הצ׳קליסט נכשלה')); setLoading(false) })
  }, [])

  useEffect(() => {
    if (!manageAny) return
    api.get<UserForTask[]>('/users/for-tasks').then((r) => setUsers(r.data)).catch(() => setUsers([]))
  }, [manageAny])

  const load = useCallback(async () => {
    if (!activeKey) return
    setLoading(true)
    try {
      setItems(await reportCatalogApi.list(activeKey, showArchived))
      setError(null)
    } catch (err) {
      setError(catalogErrorMessage(err, 'טעינת הרשימה נכשלה'))
    } finally {
      setLoading(false)
    }
  }, [activeKey, showArchived])

  useEffect(() => { load() }, [load])

  const linksTo = canManage ? activeType?.links_to ?? null : null
  useEffect(() => {
    if (!linksTo) { setLinkTargets([]); return }
    reportCatalogApi.list(linksTo, true).then(setLinkTargets).catch(() => setLinkTargets([]))
  }, [linksTo])

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    setBusy(true)
    try {
      await action()
      await load()
    } catch (err) {
      setError(catalogErrorMessage(err, fallback))
    } finally {
      setBusy(false)
    }
  }

  const active = items.filter((i) => !i.is_archived)
  const archived = items.filter((i) => i.is_archived)
  const shown = showArchived ? archived : active

  const move = (index: number, delta: number) => {
    if (!activeKey) return
    const ids = active.map((i) => i.id)
    const target = index + delta
    if (target < 0 || target >= ids.length) return
    ;[ids[index], ids[target]] = [ids[target], ids[index]]
    run(() => reportCatalogApi.reorder(activeKey, ids), 'שינוי הסדר נכשל')
  }

  const save = async (input: Partial<ChecklistItemInput>) => {
    if (!activeKey) return
    if (editing === 'new') await reportCatalogApi.create(activeKey, input)
    else if (editing) await reportCatalogApi.update(editing.id, input)
    await load()
  }

  const pickModule = (group: ModuleGroup) => {
    if (group.module !== activeModule?.module) setActiveKey(group.moduleTypes[0].key)
  }

  const columns = (activeType?.has_report_defaults ? 4 : 2) + (linkColumnLabel ? 1 : 0)

  const row = (item: ChecklistItem, index: number | null) => (
    <tr key={item.id} className="group hover:bg-gray-50/80 dark:hover:bg-gray-700/30">
      <td className={TD}>
        <div className="font-semibold text-gray-900 dark:text-white">{item.name}</div>
        {item.description && (
          <div className="mt-0.5 text-sm text-gray-500 dark:text-gray-400 line-clamp-1 max-w-xl" title={item.description}>
            {item.description}
          </div>
        )}
      </td>
      {linkColumnLabel && (
        <td className={TD}>
          {item.linked_items.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {item.linked_items.map((l) => (
                <span key={l.id} title={l.is_archived ? 'בארכיון' : undefined}
                  className={cn('rounded-full px-2.5 py-0.5 text-xs font-medium',
                    l.is_archived ? 'bg-gray-100 text-gray-500 line-through dark:bg-gray-700 dark:text-gray-400' : colors.badge)}>
                  {l.name}
                </span>
              ))}
            </div>
          ) : (
            <span className="text-xs text-gray-400">{linkTargetType ? 'ללא שיוך' : '—'}</span>
          )}
        </td>
      )}
      {activeType?.has_report_defaults && (
        <>
          <td className={TD}>
            {item.default_primary_assignee ? (
              <div className="flex items-center gap-2">
                <div className="flex -space-x-2 space-x-reverse">
                  {[item.default_primary_assignee, ...item.default_assignees].slice(0, 3).map((u) => (
                    <span key={u.id} title={u.full_name}
                      className={cn('w-7 h-7 rounded-full border-2 border-white dark:border-gray-800 text-[11px] font-semibold flex items-center justify-center', colors.icon)}>
                      {initials(u.full_name)}
                    </span>
                  ))}
                </div>
                <span className="text-sm text-gray-700 dark:text-gray-300">
                  {item.default_primary_assignee.full_name}
                  {item.default_assignees.length > 0 && (
                    <span className="text-gray-500 dark:text-gray-400" title={item.default_assignees.map((u) => u.full_name).join(', ')}>
                      {' '}+{item.default_assignees.length}
                    </span>
                  )}
                </span>
              </div>
            ) : <span className="text-gray-400">—</span>}
          </td>
          <td className={TD}>
            {item.default_reminder_days
              ? <span className="inline-block rounded-full bg-gray-100 dark:bg-gray-700 px-2.5 py-0.5 text-xs text-gray-700 dark:text-gray-200">{item.default_reminder_days} ימים</span>
              : <span className="text-gray-400">—</span>}
          </td>
        </>
      )}
      <td className={cn(TD, 'whitespace-nowrap text-left')}>
        {canManage && (
          <div className="inline-flex items-center gap-0.5 md:opacity-0 md:group-hover:opacity-100 md:focus-within:opacity-100 transition-opacity">
            {index !== null && (
              <>
                <button type="button" className={ICON_BUTTON} title="העלאה" aria-label={`העלאת ${item.name}`}
                  disabled={busy || index === 0} onClick={() => move(index, -1)}><ArrowUp className="w-4 h-4" /></button>
                <button type="button" className={ICON_BUTTON} title="הורדה" aria-label={`הורדת ${item.name}`}
                  disabled={busy || index === active.length - 1} onClick={() => move(index, 1)}><ArrowDown className="w-4 h-4" /></button>
              </>
            )}
            <button type="button" className={ICON_BUTTON} title="עריכה" aria-label={`עריכת ${item.name}`}
              disabled={busy} onClick={() => setEditing(item)}><Pencil className="w-4 h-4" /></button>
            {item.is_archived ? (
              <button type="button" className={ICON_BUTTON} title="שחזור" aria-label={`שחזור ${item.name}`}
                disabled={busy} onClick={() => run(() => reportCatalogApi.restore(item.id), 'השחזור נכשל')}>
                <ArchiveRestore className="w-4 h-4" />
              </button>
            ) : (
              <button type="button" className={ICON_BUTTON} title="העברה לארכיון" aria-label={`העברת ${item.name} לארכיון`}
                disabled={busy} onClick={() => run(() => reportCatalogApi.archive(item.id), 'ההעברה לארכיון נכשלה')}>
                <Archive className="w-4 h-4" />
              </button>
            )}
          </div>
        )}
      </td>
    </tr>
  )

  return (
    <div dir="rtl" className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-xl bg-gray-100 dark:bg-gray-800 flex items-center justify-center">
            <ListChecks className="w-6 h-6 text-gray-700 dark:text-gray-200" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">צ׳קליסטים</h1>
            <p className="text-sm text-gray-500 dark:text-gray-400">ניהול צ׳קליסטים לפי מודול</p>
          </div>
        </div>
        {canManage && activeType && (
          <button type="button" onClick={() => setEditing('new')}
            className={cn('inline-flex items-center gap-2 h-11 px-5 rounded-xl font-semibold shadow-sm transition-colors', colors.button)}>
            <Plus className="w-4 h-4" />{activeType.label} חדש
          </button>
        )}
      </header>

      {modules.length > 0 && (
        <nav aria-label="מודולים" className="flex flex-wrap gap-3">
          {modules.map((group) => {
            const palette = PALETTE[group.color] ?? PALETTE.blue
            const Icon = MODULE_ICONS[group.module] ?? Layers
            const selected = group.module === activeModule?.module
            return (
              <button key={group.module} type="button" aria-pressed={selected} onClick={() => pickModule(group)}
                className={cn('flex items-center gap-3 min-w-[13rem] rounded-2xl border bg-white dark:bg-gray-800 px-4 py-3 text-right transition',
                  selected ? palette.cardActive : cn('border-gray-200 dark:border-gray-700', palette.card))}>
                <span className={cn('w-10 h-10 rounded-xl flex items-center justify-center', palette.icon)}>
                  <Icon className="w-5 h-5" />
                </span>
                <span>
                  <span className="block font-bold text-gray-900 dark:text-white">{group.label}</span>
                  <span className="block text-xs text-gray-500 dark:text-gray-400">
                    {group.moduleTypes.map((t) => t.label).join(' · ')}
                  </span>
                </span>
              </button>
            )
          })}
        </nav>
      )}

      {activeModule && (
        <div className="flex flex-wrap items-end justify-between gap-3 border-b border-gray-200 dark:border-gray-700">
          <div role="tablist" aria-label={`צ׳קליסטים של ${activeModule.label}`} className="flex gap-6">
            {activeModule.moduleTypes.map((t) => {
              const selected = t.key === activeKey
              return (
                <button key={t.key} type="button" role="tab" aria-selected={selected} onClick={() => setActiveKey(t.key)}
                  className={cn('-mb-px border-b-[3px] px-1 pb-3 text-[15px] transition-colors',
                    selected ? cn('font-semibold', colors.tab) : 'border-transparent font-medium text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200')}>
                  {t.label}
                </button>
              )
            })}
          </div>
          <div role="group" aria-label="תצוגה" className="mb-2.5 flex rounded-lg bg-gray-100 dark:bg-gray-800 p-1 text-sm">
            {[{ value: false, label: 'פעילים' }, { value: true, label: 'ארכיון' }].map((opt) => (
              <button key={opt.label} type="button" aria-pressed={showArchived === opt.value} onClick={() => setShowArchived(opt.value)}
                className={cn('rounded-md px-3.5 py-1.5 font-medium transition',
                  showArchived === opt.value ? 'bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-sm' : 'text-gray-600 dark:text-gray-300')}>
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          {error}
        </div>
      )}

      {activeType && !loading && shown.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-2xl border border-dashed border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-6 py-16 text-center">
          <span className={cn('w-16 h-16 rounded-full flex items-center justify-center', colors.soft)}>
            <FolderPlus className="w-8 h-8" />
          </span>
          <h2 className="text-lg font-bold text-gray-900 dark:text-white">
            {showArchived ? 'אין פריטים בארכיון' : `עדיין לא הוגדר ${activeType.label}`}
          </h2>
          {!showArchived && canManage && (
            <button type="button" onClick={() => setEditing('new')}
              className={cn('mt-1 inline-flex items-center gap-2 h-11 px-5 rounded-xl font-semibold', colors.button)}>
              <Plus className="w-4 h-4" />הוספת {activeType.label} ראשון
            </button>
          )}
        </div>
      ) : activeType && (
        <div className="overflow-x-auto rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-gray-50/80 dark:bg-gray-900/40 text-gray-500 dark:text-gray-400">
              <tr>
                <th className={TH}>שם ותיאור</th>
                {linkColumnLabel && <th className={TH}>{linkColumnLabel}</th>}
                {activeType.has_report_defaults && (
                  <>
                    <th className={TH}>אחראים כברירת מחדל</th>
                    <th className={TH}>ימי תזכורת</th>
                  </>
                )}
                <th className={TH}><span className="sr-only">פעולות</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {loading && shown.length === 0 && (
                <tr><td colSpan={columns} className="px-4 py-4"><div className="h-4 rounded bg-gray-100 dark:bg-gray-700 animate-pulse" /></td></tr>
              )}
              {showArchived ? archived.map((item) => row(item, null)) : active.map((item, index) => row(item, index))}
            </tbody>
          </table>
        </div>
      )}

      {activeType && (
        <ChecklistItemModal
          isOpen={editing !== null}
          type={activeType}
          item={editing === 'new' ? null : editing}
          users={users}
          linkTargets={linkTargets}
          linkLabel={linkTargetType?.plural_label ?? ''}
          onClose={() => setEditing(null)}
          onSave={save}
        />
      )}
    </div>
  )
}
