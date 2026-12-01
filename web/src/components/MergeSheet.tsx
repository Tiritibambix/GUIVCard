import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'

import type { Conflict, MergeField } from '@/api/client'
import { useFocusTrap } from '@/hooks/useFocusTrap'

/** Deciding, field by field, when both sides really did change the same thing.
 *
 * Only the fields in contention are a decision. The ones where only one side
 * moved are listed too, but as information: they are already settled, and
 * presenting them as choices would bury the one question that matters.
 *
 * Choosing "theirs" for a field simply drops it from what gets sent. A field
 * the payload does not mention is one the server leaves exactly as it is, so
 * keeping their version is not a write at all.
 */
export function MergeSheet({
  conflict,
  busy,
  onResolve,
  onCancel,
}: {
  conflict: Conflict
  busy: boolean
  onResolve: (keepTheirs: string[]) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const panel = useRef<HTMLDivElement>(null)
  useFocusTrap(panel, onCancel)

  const clashes = conflict.fields.filter((field) => field.kind === 'clash')
  const settled = conflict.fields.filter((field) => field.kind === 'auto')

  const [keepTheirs, setKeepTheirs] = useState<string[]>([])

  const toggle = (path: string, theirs: boolean) =>
    setKeepTheirs((current) =>
      theirs ? [...new Set([...current, path])] : current.filter((p) => p !== path),
    )

  return createPortal(
    <div className="fixed inset-0 z-[65] flex items-end justify-center bg-black/70 p-0 backdrop-blur-sm md:items-center md:p-4">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={t('merge.title')}
        className="max-h-[92vh] w-full overflow-y-auto rounded-t-2xl border border-warn/30 bg-surface p-5 md:max-w-xl md:rounded-2xl md:p-6"
      >
        <h2 className="font-display text-xl text-text">{t('merge.title')}</h2>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          {conflict.base_available ? t('merge.intro') : t('merge.introNoBase')}
        </p>

        <div className="mt-5 space-y-4">
          {clashes.map((field) => (
            <fieldset
              key={field.path}
              className="rounded-xl border border-border2 p-3"
            >
              <legend className="px-1 text-[0.7rem] font-semibold uppercase tracking-wider text-muted2">
                {t(`merge.field.${field.path}`, { defaultValue: field.path })}
              </legend>
              <Choice
                name={field.path}
                checked={!keepTheirs.includes(field.path)}
                onChange={() => toggle(field.path, false)}
                label={t('merge.keepMine')}
                value={field.mine}
              />
              <Choice
                name={field.path}
                checked={keepTheirs.includes(field.path)}
                onChange={() => toggle(field.path, true)}
                label={t('merge.keepTheirs')}
                value={field.theirs}
              />
            </fieldset>
          ))}
        </div>

        {settled.length > 0 && (
          <details className="mt-4 border-t border-border pt-3">
            <summary className="cursor-pointer text-xs text-muted hover:text-text">
              {t('merge.alsoChanged', { count: settled.length })}
            </summary>
            <ul className="mt-2 space-y-1 text-xs text-muted2">
              {settled.map((field) => (
                <li key={field.path}>
                  {t(`merge.field.${field.path}`, { defaultValue: field.path })}
                  {' — '}
                  {show(field.theirs) || t('merge.empty')}
                </li>
              ))}
            </ul>
          </details>
        )}

        <div className="mt-6 flex justify-end gap-2 border-t border-border pt-4">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-xl border border-border2 px-4 py-2 text-sm text-muted hover:bg-surface2 hover:text-text"
          >
            {t('editor.cancel')}
          </button>
          <button
            type="button"
            onClick={() => onResolve(keepTheirs)}
            disabled={busy}
            className="rounded-xl bg-accent-strong px-5 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {busy ? t('editor.saving') : t('merge.save')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}

function Choice({
  name,
  checked,
  onChange,
  label,
  value,
}: {
  name: string
  checked: boolean
  onChange: () => void
  label: string
  value: MergeField['mine']
}) {
  const { t } = useTranslation()
  return (
    <label className="mt-2 flex cursor-pointer items-start gap-2.5 rounded-lg px-1 py-1.5 hover:bg-surface2">
      <input
        type="radio"
        name={name}
        checked={checked}
        onChange={onChange}
        className="mt-1 shrink-0 accent-accent"
      />
      <span className="min-w-0">
        <span className="block text-[0.7rem] uppercase tracking-wider text-muted2">
          {label}
        </span>
        <span className="block text-sm text-text [overflow-wrap:anywhere]">
          {show(value) || (
            <em className="text-muted2">{t('merge.empty')}</em>
          )}
        </span>
      </span>
    </label>
  )
}

/** One readable line for a value of any shape the diff can carry. */
function show(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (Array.isArray(value)) {
    return value
      .map((row) => (Array.isArray(row) ? row.filter(Boolean).join(' · ') : String(row)))
      .join(', ')
  }
  if (typeof value === 'object') {
    return Object.values(value as Record<string, unknown>)
      .map((part) => String(part ?? '').trim())
      .filter(Boolean)
      .join(', ')
  }
  return String(value)
}
