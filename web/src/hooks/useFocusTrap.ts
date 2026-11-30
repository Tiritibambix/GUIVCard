import { useEffect, type RefObject } from 'react'

/** Keep the keyboard inside an open dialog.
 *
 * The page this interface replaces moved focus into a dialog and gave it back
 * on close, but Tab could still walk out into the page behind — which its own
 * compatibility notes list as a known gap. This closes it: Tab cycles, Escape
 * leaves, and focus returns to whatever opened the dialog.
 */
export function useFocusTrap(
  ref: RefObject<HTMLElement | null>,
  onEscape?: () => void,
): void {
  useEffect(() => {
    const container = ref.current
    if (!container) return

    const previous = document.activeElement as HTMLElement | null

    const focusable = () =>
      [
        ...container.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ].filter((element) => element.offsetParent !== null || element === document.activeElement)

    // A form that asked for autoFocus has already put the cursor where it
    // wants it. Only place focus when nothing inside has it, or opening a
    // dialog would land on its close button instead of its first field.
    if (!container.contains(document.activeElement)) {
      const first = focusable()[0]
      if (first) first.focus()
      else container.focus()
    }

    const panel = container

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape' && onEscape) {
        event.stopPropagation()
        onEscape()
        return
      }
      if (event.key !== 'Tab') return

      const elements = focusable()
      if (elements.length === 0) return
      const firstElement = elements[0]
      const lastElement = elements[elements.length - 1]
      const active = document.activeElement

      if (event.shiftKey && (active === firstElement || !panel.contains(active))) {
        event.preventDefault()
        lastElement.focus()
      } else if (!event.shiftKey && active === lastElement) {
        event.preventDefault()
        firstElement.focus()
      }
    }

    container.addEventListener('keydown', onKeyDown)
    return () => {
      container.removeEventListener('keydown', onKeyDown)
      // Give the keyboard back to whatever opened the dialog.
      if (previous && document.contains(previous)) previous.focus()
    }
  }, [ref, onEscape])
}
