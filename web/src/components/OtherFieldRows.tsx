import { RotateCcw, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { ExtraField } from '@/api/types'

/** The properties the editor has no field of its own for.
 *
 * They used to be read-only, which is fine until a card arrives with
 * something a buggy client put there — and then the one thing you want to do
 * with it is the one thing you cannot. Each is now editable or removable,
 * addressed by property *and* instance, so one of three X-FOO lines can be
 * corrected and the others left alone.
 *
 * Two are deliberately not offered: a value too long to show in full, because
 * rewriting it from a truncated input would silently cut it; and a structured
 * or binary one, because a single text input is not how a photo or a
 * multi-component value is repaired. Those stay read-only.
 */
export interface OtherFieldEdit {
  property: string
  index: number
  /** null removes that instance. */
  value: string | null
}

export function OtherFieldRows({
  fields,
  edits,
  onChange,
  inputClass,
}: {
  fields: ExtraField[]
  edits: OtherFieldEdit[]
  onChange: (edits: OtherFieldEdit[]) => void
  inputClass: string
}) {
  const { t } = useTranslation()
  if (fields.length === 0) return null

  const keyOf = (field: ExtraField) => `${field.property}\u001f${field.index}`
  const editOf = (field: ExtraField) =>
    edits.find(
      (edit) => edit.property === field.property && edit.index === field.index,
    )

  function set(field: ExtraField, value: string | null) {
    const rest = edits.filter(
      (edit) => !(edit.property === field.property && edit.index === field.index),
    )
    onChange([...rest, { property: field.property, index: field.index, value }])
  }

  function reset(field: ExtraField) {
    onChange(
      edits.filter(
        (edit) => !(edit.property === field.property && edit.index === field.index),
      ),
    )
  }

  return (
    <details className="mt-5 rounded-xl border border-border2 p-3">
      <summary className="cursor-pointer text-xs text-muted hover:text-text">
        {t('card.otherFields')} ({fields.length})
      </summary>

      <p className="mt-2 text-[0.7rem] leading-relaxed text-muted2">
        {t('editor.otherFieldsHint')}
      </p>

      <div className="mt-3 space-y-2">
        {fields.map((field) => {
          const edit = editOf(field)
          const removed = edit?.value === null
          const label = t(`property.${field.property}`, {
            defaultValue: field.label || field.property.toUpperCase(),
          })

          return (
            <div key={keyOf(field)} className="flex items-end gap-2">
              <label className="min-w-0 flex-1">
                <span className="text-[0.65rem] uppercase tracking-wider text-muted2">
                  {label}
                  {field.truncated && (
                    <span className="ml-1.5 normal-case tracking-normal">
                      ({t('editor.tooLongToEdit')})
                    </span>
                  )}
                </span>
                <input
                  value={removed ? '' : (edit?.value ?? field.value)}
                  onChange={(event) => set(field, event.target.value)}
                  readOnly={!field.editable || removed}
                  className={`${inputClass} mt-1 ${
                    removed ? 'line-through opacity-50' : ''
                  } ${!field.editable ? 'text-muted2' : ''}`}
                />
              </label>

              {removed ? (
                <button
                  type="button"
                  onClick={() => reset(field)}
                  aria-label={t('editor.keepField', { name: label })}
                  className="touch-target shrink-0 rounded-lg border border-border2 p-2 text-muted hover:text-text"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => set(field, null)}
                  aria-label={t('editor.removeField', { name: label })}
                  className="touch-target shrink-0 rounded-lg border border-border2 p-2 text-muted2 hover:border-danger/30 hover:bg-danger/10 hover:text-danger"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          )
        })}
      </div>
    </details>
  )
}
