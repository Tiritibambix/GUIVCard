import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'

import en from './en.json'
import fr from './fr.json'

export const LOCALES = { en: 'English', fr: 'Français' } as const
export type Locale = keyof typeof LOCALES

const STORAGE_KEY = 'guivcard.locale'

function stored(): Locale | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY)
    return value && value in LOCALES ? (value as Locale) : null
  } catch {
    // A private window, or site data blocked. The browser's own preference
    // still applies, so there is nothing to recover from.
    return null
  }
}

function preferred(): Locale {
  const fromStorage = stored()
  if (fromStorage) return fromStorage
  for (const tag of navigator.languages ?? [navigator.language]) {
    const base = tag.split('-')[0]
    if (base in LOCALES) return base as Locale
  }
  return 'en'
}

export function setLocale(locale: Locale): void {
  void i18next.changeLanguage(locale)
  document.documentElement.lang = locale
  try {
    window.localStorage.setItem(STORAGE_KEY, locale)
  } catch {
    // Remembering it is a convenience, not a requirement.
  }
}

void i18next.use(initReactI18next).init({
  resources: { en: { translation: en }, fr: { translation: fr } },
  lng: preferred(),
  fallbackLng: 'en',
  // React escapes for us; i18next doing it again mangles an apostrophe.
  interpolation: { escapeValue: false },
})

document.documentElement.lang = i18next.language

export default i18next
