import { useEffect, useState } from 'react'
import { Building2, Check, CheckSquare, Square, Monitor } from 'lucide-react'
import type { BuildingCreate, BuildingListItem, BuildingUpdate } from '../../types/api'
import { ACCENT } from './constants'
import ModalShell from './ModalShell'
import { LabeledField, PrimaryButton, SecondaryButton, Stepper, TextField } from './FormControls'

interface CreateBuildingModalProps {
  isOpen: boolean
  onClose: () => void
  /** The parent project the building belongs to (fixed; shown read-only). */
  projectName: string
  /** When set, the modal edits this building; otherwise it creates a new one. */
  building?: BuildingListItem | null
  onCreate?: (payload: BuildingCreate) => void
  onUpdate?: (changes: BuildingUpdate) => void
  submitting?: boolean
  /** API error to show inside the modal (e.g. a duplicate name, 409). */
  error?: string | null
}

const DEFAULT_FLOORS = 5
const DEFAULT_UNITS_PER_FLOOR = 4
const DEFAULT_FIRST_UNIT_NUMBER = 1

function Toggle({ checked, onChange, title, hint, icon: Icon }: {
  checked: boolean
  onChange: () => void
  title: string
  hint: string
  icon?: React.ComponentType<{ className?: string; style?: React.CSSProperties }>
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={title}
      onClick={onChange}
      dir="rtl"
      className="text-right rounded-xl px-3.5 py-3 flex items-center gap-3 border transition-colors"
      style={{ borderColor: checked ? ACCENT : '#E2E2E8', background: checked ? `${ACCENT}12` : 'transparent' }}
    >
      {checked ? <CheckSquare className="w-5 h-5" style={{ color: ACCENT }} /> : <Square className="w-5 h-5 text-gray-400" />}
      <span className="flex-1 leading-tight">
        <span className="flex items-center gap-1.5 text-sm font-bold text-gray-900 dark:text-white">
          {Icon && <Icon className="w-4 h-4" style={{ color: ACCENT }} />}
          {title}
        </span>
        <span className="block text-xs font-semibold text-gray-500 dark:text-gray-400">{hint}</span>
      </span>
    </button>
  )
}

/**
 * Create or edit a building of a parent project (פרויקט על). The project is fixed —
 * it comes from the screen, is shown read-only and is never sent. Editing exposes only
 * name, address, compound, common areas and desk visibility (no floor layout).
 */
export default function CreateBuildingModal({
  isOpen,
  onClose,
  projectName,
  building,
  onCreate,
  onUpdate,
  submitting,
  error,
}: CreateBuildingModalProps) {
  const editing = !!building
  const [name, setName] = useState('')
  const [address, setAddress] = useState('')
  const [compoundName, setCompoundName] = useState('')
  const [floors, setFloors] = useState(DEFAULT_FLOORS)
  const [unitsPerFloor, setUnitsPerFloor] = useState(DEFAULT_UNITS_PER_FLOOR)
  const [firstUnitNumber, setFirstUnitNumber] = useState(DEFAULT_FIRST_UNIT_NUMBER)
  const [hasCommonAreas, setHasCommonAreas] = useState(true)
  // New buildings are hidden at the desk unless explicitly shown.
  const [showInDesk, setShowInDesk] = useState(false)

  useEffect(() => {
    if (!isOpen) return
    setName(building?.name ?? '')
    setAddress(building?.address ?? '')
    setCompoundName(building?.compound_name ?? '')
    setHasCommonAreas(building ? building.has_common_areas : true)
    setShowInDesk(building ? building.show_in_reception_desk : false)
    setFloors(DEFAULT_FLOORS)
    setUnitsPerFloor(DEFAULT_UNITS_PER_FLOOR)
    setFirstUnitNumber(DEFAULT_FIRST_UNIT_NUMBER)
  }, [isOpen, building])

  const totalUnits = floors * unitsPerFloor
  const lastUnitNumber = firstUnitNumber + totalUnits - 1
  const canSubmit = name.trim().length > 0 && !submitting

  const handleSubmit = () => {
    if (!canSubmit) return
    const common = {
      name: name.trim(),
      address: address.trim() || null,
      compound_name: compoundName.trim() || null,
      has_common_areas: hasCommonAreas,
      show_in_reception_desk: showInDesk,
    }
    if (editing) {
      onUpdate?.(common)
      return
    }
    onCreate?.({ ...common, floors_count: floors, units_per_floor: unitsPerFloor, first_unit_number: firstUnitNumber })
  }

  return (
    <ModalShell
      isOpen={isOpen}
      onClose={onClose}
      icon={Building2}
      title={editing ? 'עריכת בניין' : 'הקמת בניין חדש'}
      subtitle={`פרויקט: ${projectName} — השיוך לפרויקט קבוע ואינו ניתן לשינוי.`}
      footer={
        <>
          <SecondaryButton onClick={onClose}>ביטול</SecondaryButton>
          <PrimaryButton onClick={handleSubmit} disabled={!canSubmit} icon={Check}>
            {editing ? 'שמירה' : 'הקם בניין'}
          </PrimaryButton>
        </>
      }
    >
      {error && (
        <p role="alert" className="text-sm font-semibold text-red-700 dark:text-red-300 bg-red-50 dark:bg-red-900/20 rounded-xl px-3.5 py-2.5">
          {error}
        </p>
      )}

      <LabeledField label="שם הבניין / אזור">
        <TextField value={name} onChange={setName} placeholder="לדוגמה: אזור צפוני, בניין D" />
      </LabeledField>

      <LabeledField label="מתחם (אופציונלי)">
        <TextField value={compoundName} onChange={setCompoundName} placeholder="שם המתחם" />
      </LabeledField>

      <LabeledField label="כתובת (אופציונלי)">
        <TextField value={address} onChange={setAddress} placeholder="רחוב ומספר" />
      </LabeledField>

      {!editing && (
        <>
          <div className="flex gap-3">
            <div className="flex-1">
              <LabeledField label="מספר קומות">
                <Stepper value={floors} min={1} max={40} onChange={setFloors} />
              </LabeledField>
            </div>
            <div className="flex-1">
              <LabeledField label="דירות בקומה">
                <Stepper value={unitsPerFloor} min={1} max={12} onChange={setUnitsPerFloor} />
              </LabeledField>
            </div>
          </div>
          <LabeledField label="מספר הדירה הראשונה">
            <Stepper value={firstUnitNumber} min={1} max={9999} onChange={setFirstUnitNumber} />
          </LabeledField>
        </>
      )}

      <Toggle
        checked={hasCommonAreas}
        onChange={() => setHasCommonAreas((current) => !current)}
        title="כלול שטחים משותפים"
        hint="לובי, חניון ומחסנים — אזורים שאינם נכס מגורים"
      />

      <Toggle
        checked={showInDesk}
        onChange={() => setShowInDesk((current) => !current)}
        title="הצג בדלפק הבניין"
        hint="ההצגה בדלפק אינה מעניקה הרשאה — המשתמש עדיין צריך הרשאה לבניין"
        icon={Monitor}
      />

      {!editing && (
        <div className="text-xs font-semibold text-gray-500 dark:text-gray-400 bg-gray-50 dark:bg-gray-700/50 rounded-xl px-3.5 py-2.5 leading-relaxed">
          ייווצרו <b className="text-gray-900 dark:text-white">{totalUnits}</b> דירות ב-
          <b className="text-gray-900 dark:text-white"> {floors}</b> קומות, ממוספרות
          <b className="text-gray-900 dark:text-white"> {firstUnitNumber}</b> עד
          <b className="text-gray-900 dark:text-white"> {lastUnitNumber}</b> בסדר עולה.
        </div>
      )}
    </ModalShell>
  )
}
