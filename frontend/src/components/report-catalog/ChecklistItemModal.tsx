import { useEffect, useMemo, useState } from 'react'
import { ListChecks } from 'lucide-react'
import type { UserForTask } from '../../pages/TaskCalendar'
import {
  catalogErrorMessage,
  type ChecklistItem,
  type ChecklistItemInput,
  type ChecklistType,
} from '../../lib/reportCatalogApi'
import CollectionModal, { ErrorBanner, Field, PrimaryButton, SecondaryButton } from '../collection/CollectionModal'
import { FIELD_CLASS } from '../collection/collectionUtils'
import SearchableMultiSelect, { type ComboOption } from '../task-management/SearchableMultiSelect'

export const NAME_MAX = 255
export const DESCRIPTION_MAX = 5000

interface ChecklistItemModalProps {
  isOpen: boolean
  type: ChecklistType
  /** The item being edited, or null for a new one. */
  item: ChecklistItem | null
  users: UserForTask[]
  /** Items of the type's links_to type (e.g. every folder type, archived included), or []. */
  linkTargets?: ChecklistItem[]
  /** Label of the links_to type, e.g. 'סוג תיקייה'. */
  linkLabel?: string
  onClose: () => void
  /** Saves; sends only the changed fields when editing. */
  onSave: (input: Partial<ChecklistItemInput>) => Promise<void>
}

function sameIds(a: number[], b: number[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i])
}

function sameSet(a: number[], b: number[]): boolean {
  return a.length === b.length && a.every((id) => b.includes(id))
}

/** Create / edit a catalog item. Report defaults appear only on a type that takes them. */
export default function ChecklistItemModal({
  isOpen, type, item, users, linkTargets = [], linkLabel = '', onClose, onSave,
}: ChecklistItemModalProps) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [primaryId, setPrimaryId] = useState<number[]>([])
  const [reminderDays, setReminderDays] = useState('')
  const [assigneeIds, setAssigneeIds] = useState<number[]>([])
  const [linkedIds, setLinkedIds] = useState<number[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!isOpen) return
    setName(item?.name ?? '')
    setDescription(item?.description ?? '')
    setPrimaryId(item?.default_primary_assignee ? [item.default_primary_assignee.id] : [])
    setReminderDays(item?.default_reminder_days ? String(item.default_reminder_days) : '')
    setAssigneeIds(item?.default_assignees.map((u) => u.id) ?? [])
    setLinkedIds(item?.linked_items.map((i) => i.id) ?? [])
    setError(null)
  }, [isOpen, item])

  const options = useMemo<ComboOption[]>(() => users.map((u) => ({ id: u.id, label: u.full_name })), [users])
  const nameLocked = Boolean(item && type.name_locked)
  // Active targets, plus archived ones this item is already linked to (kept, removable).
  const linkOptions = useMemo<ComboOption[]>(() => {
    const current = new Set(item?.linked_items.map((i) => i.id) ?? [])
    return linkTargets
      .filter((t) => !t.is_archived || current.has(t.id))
      .map((t) => ({ id: t.id, label: t.is_archived ? `${t.name} (בארכיון)` : t.name }))
  }, [linkTargets, item])

  const submit = async () => {
    const n = name.trim()
    const d = description.trim() || null
    if (!n) { setError('יש להזין שם'); return }

    const full: Partial<ChecklistItemInput> = { name: n, description: d }
    if (type.has_report_defaults) {
      const days = reminderDays.trim() === '' ? null : Number(reminderDays)
      if (days !== null && (!Number.isInteger(days) || days <= 0)) {
        setError('ימי תזכורת חייבים להיות מספר שלם גדול מאפס, או ריק')
        return
      }
      full.default_primary_assignee_id = primaryId[0] ?? null
      full.default_reminder_days = days
      full.default_assignee_ids = assigneeIds
    }

    if (type.links_to) full.linked_item_ids = linkedIds

    let input: Partial<ChecklistItemInput> = full
    if (item) {
      input = {}
      if (!nameLocked && n !== item.name) input.name = n
      if (d !== (item.description ?? null)) input.description = d
      if (type.has_report_defaults) {
        if (full.default_primary_assignee_id !== (item.default_primary_assignee?.id ?? null)) {
          input.default_primary_assignee_id = full.default_primary_assignee_id
        }
        if (full.default_reminder_days !== item.default_reminder_days) {
          input.default_reminder_days = full.default_reminder_days
        }
        if (!sameIds(assigneeIds, item.default_assignees.map((u) => u.id))) {
          input.default_assignee_ids = assigneeIds
        }
      }
      if (type.links_to && !sameSet(linkedIds, item.linked_items.map((i) => i.id))) {
        input.linked_item_ids = linkedIds
      }
      if (Object.keys(input).length === 0) { onClose(); return }
    }

    setSaving(true)
    setError(null)
    try {
      await onSave(input)
      onClose()
    } catch (err) {
      setError(catalogErrorMessage(err, 'השמירה נכשלה'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <CollectionModal
      isOpen={isOpen}
      onClose={onClose}
      icon={ListChecks}
      title={item ? `עריכת ${type.label}` : `${type.label} חדש`}
      maxWidth="max-w-2xl"
      footer={
        <>
          <PrimaryButton onClick={submit} disabled={saving}>{saving ? 'שומר...' : 'שמירה'}</PrimaryButton>
          <SecondaryButton onClick={onClose} disabled={saving}>ביטול</SecondaryButton>
        </>
      }
    >
      <ErrorBanner message={error} />
      <Field label="שם" required>
        <input
          className={FIELD_CLASS}
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={NAME_MAX}
          disabled={nameLocked}
          autoFocus={!nameLocked}
        />
        {type.name_locked && (
          <span className="block text-xs text-gray-500 dark:text-gray-400 mt-1">
            {item ? 'לא ניתן לשנות את השם לאחר היצירה.' : 'שימו לב: לא ניתן יהיה לשנות את השם לאחר היצירה.'}
          </span>
        )}
      </Field>
      <Field label="תיאור (לא חובה)">
        <textarea
          className={`${FIELD_CLASS} min-h-[6rem]`}
          rows={4}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          maxLength={DESCRIPTION_MAX}
        />
      </Field>

      {type.links_to && (
        <div>
          <SearchableMultiSelect
            label={`${linkLabel || 'שיוך'} (אפשר לבחור כמה)`}
            options={linkOptions}
            selectedIds={linkedIds}
            onChange={setLinkedIds}
            placeholder={`בחר ${linkLabel || 'פריטים'}...`}
            emptyText="אין פריטים פעילים לבחירה"
          />
          <span className="block text-xs text-gray-500 dark:text-gray-400 mt-1">
            {linkedIds.length === 0
              ? 'ללא שיוך לא ניתן יהיה ליצור דוחות מסוג זה באף תיקייה.'
              : 'דוחות מסוג זה יוצעו ליצירה רק בתיקיות מהסוגים שנבחרו.'}
          </span>
        </div>
      )}

      {type.has_report_defaults && (
        <>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            ברירות מחדל לדוח חדש מסוג זה. כל השדות רשות, וניתן לשנות אותם בכל דוח.
          </p>
          <SearchableMultiSelect
            label="אחראי ראשי (לא חובה)"
            options={options}
            selectedIds={primaryId}
            onChange={(ids) => setPrimaryId(ids.slice(-1))}
            placeholder="בחר אחראי..."
            emptyText="אין משתמשים זמינים"
          />
          <SearchableMultiSelect
            label="אחראים נוספים (לא חובה)"
            options={options}
            selectedIds={assigneeIds}
            onChange={setAssigneeIds}
            placeholder="בחר אחראים..."
            emptyText="אין משתמשים זמינים"
          />
          <Field label="ימי תזכורת לפני תאריך הסיום (לא חובה)">
            <input
              className={FIELD_CLASS}
              type="number"
              min={1}
              inputMode="numeric"
              value={reminderDays}
              onChange={(e) => setReminderDays(e.target.value)}
            />
          </Field>
        </>
      )}
    </CollectionModal>
  )
}
