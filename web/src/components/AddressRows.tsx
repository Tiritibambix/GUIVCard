import { useState } from 'react'
import { ChevronDown, Plus, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { Address } from '@/api/types'

/** Every address on the card, with every one of its seven components.
 *
 * The form used to show four components of the *first* address. A card that
 * had been through a few transfers could therefore carry three of them, show
 * all three on the card, and offer one for editing — so junk was visible and
 * not removable. Each address is now a row like a phone number, with its own
 * remove button.
 *
 * The three components people rarely fill in — post box, extended address,
 * region — are behind a disclosure, because they matter when a card arrives
 * carrying them and would be clutter the rest of the time.
 */
export type AddressRow = Address

export const EMPTY_ADDRESS: AddressRow = {
  type: '', label: '', box: '', extended: '', street: '',
  city: '', region: '', postal: '', country: '',
}

const KINDS = ['HOME', 'WORK', 'OTHER']

export function AddressRows({
  rows,
  onChange,
  inputClass,
}: {
  rows: AddressRow[]
  onChange: (rows: AddressRow[]) => void
  inputClass: string
}) {
  const { t } = useTranslation()

  const set = (index: number, patch: Partial<AddressRow>) =>
    onChange(rows.map((row, position) =>
      position === index ? { ...row, ...patch } : row))

  return (
    <div className="mt-4">
      <h3 className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
        {t('editor.address')}
      </h3>

      <div className="mt-1.5 space-y-3">
        {rows.map((row, index) => (
          <AddressCard
            key={index}
            row={row}
            inputClass={inputClass}
            onChange={(patch) => set(index, patch)}
            onRemove={() =>
              onChange(rows.filter((_, position) => position !== index))
            }
          />
        ))}
      </div>

      <button
        type="button"
        onClick={() => onChange([...rows, { ...EMPTY_ADDRESS }])}
        className="mt-2 flex items-center gap-1.5 rounded-lg border border-dashed border-border2 px-3 py-1.5 text-xs text-muted hover:border-solid hover:bg-surface2 hover:text-text"
      >
        <Plus aria-hidden="true" className="h-3 w-3" />
        {t('editor.addAddress')}
      </button>
    </div>
  )
}

function AddressCard({
  row,
  inputClass,
  onChange,
  onRemove,
}: {
  row: AddressRow
  inputClass: string
  onChange: (patch: Partial<AddressRow>) => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  // Open from the start when the card already carries one of them, so an
  // address that arrived with a post box does not hide it.
  const [showRest, setShowRest] = useState(
    Boolean(row.box || row.extended || row.region),
  )

  return (
    <div className="rounded-xl border border-border2 p-3">
      <div className="flex items-center gap-2">
        <select
          value={KINDS.includes(row.type) ? row.type : ''}
          onChange={(event) => onChange({ type: event.target.value })}
          aria-label={t('editor.kind')}
          className="w-28 shrink-0 rounded-lg border border-border2 bg-bg px-2 py-1.5 text-xs text-muted focus:border-accent"
        >
          <option value="">{t('editor.noKind')}</option>
          {KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {t(`type.${kind}`, { defaultValue: kind })}
            </option>
          ))}
        </select>
        {row.label && !row.type && (
          <span className="rounded-full border border-border px-2 py-0.5 text-[0.65rem] text-muted2">
            {row.label}
          </span>
        )}
        <span className="flex-1" />
        <button
          type="button"
          onClick={onRemove}
          aria-label={t('editor.removeAddress')}
          className="touch-target shrink-0 rounded-lg border border-border2 p-1.5 text-muted2 hover:border-danger/30 hover:bg-danger/10 hover:text-danger"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Line label={t('editor.street')} value={row.street}
              onChange={(street) => onChange({ street })} className={inputClass} />
        <Line label={t('editor.city')} value={row.city}
              onChange={(city) => onChange({ city })} className={inputClass} />
        <Line label={t('editor.postal')} value={row.postal}
              onChange={(postal) => onChange({ postal })} className={inputClass} />
        <Line label={t('editor.country')} value={row.country}
              onChange={(country) => onChange({ country })} className={inputClass} />
      </div>

      <button
        type="button"
        onClick={() => setShowRest((shown) => !shown)}
        aria-expanded={showRest}
        className="mt-2 flex items-center gap-1 text-[0.7rem] text-muted2 hover:text-text"
      >
        <ChevronDown
          aria-hidden="true"
          className={`h-3 w-3 transition-transform ${showRest ? 'rotate-180' : ''}`}
        />
        {t('editor.moreComponents')}
      </button>

      {showRest && (
        <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
          <Line label={t('editor.box')} value={row.box}
                onChange={(box) => onChange({ box })} className={inputClass} />
          <Line label={t('editor.extended')} value={row.extended}
                onChange={(extended) => onChange({ extended })} className={inputClass} />
          <Line label={t('editor.region')} value={row.region}
                onChange={(region) => onChange({ region })} className={inputClass} />
        </div>
      )}
    </div>
  )
}

function Line({
  label,
  value,
  onChange,
  className,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  className: string
}) {
  return (
    <label className="block">
      <span className="text-[0.65rem] uppercase tracking-wider text-muted2">
        {label}
      </span>
      <input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${className} mt-1`}
      />
    </label>
  )
}
