// Two checks, because one of them was not enough.
//
// First: every catalogue carries exactly the same keys. A missing one falls
// back silently to English, which is how a half-translated interface ships.
//
// Second: every key the code asks for actually exists. The first check cannot
// see a key that disappeared from *both* catalogues at once — which happened,
// and left six raw keys drawn in the sidebar where words should have been.
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = fileURLToPath(new URL('.', import.meta.url))
const messages = join(here, '..', 'src', 'i18n')
const source = join(here, '..', 'src')

const flatten = (value, prefix = '') =>
  Object.entries(value).flatMap(([key, child]) =>
    child && typeof child === 'object'
      ? flatten(child, `${prefix}${key}.`)
      : [`${prefix}${key}`],
  )

const files = readdirSync(messages).filter((name) => name.endsWith('.json'))
const catalogues = new Map(
  files.map((name) => [
    name,
    new Set(flatten(JSON.parse(readFileSync(join(messages, name), 'utf8')))),
  ]),
)

const reference = catalogues.get('en.json')
if (!reference) {
  console.error('en.json is missing; it is the fallback catalogue.')
  process.exit(1)
}

let failed = false

for (const [name, keys] of catalogues) {
  if (name === 'en.json') continue
  for (const key of [...reference].filter((key) => !keys.has(key))) {
    console.error(`${name}: missing ${key}`)
    failed = true
  }
  for (const key of [...keys].filter((key) => !reference.has(key))) {
    console.error(`${name}: unknown ${key}`)
    failed = true
  }
}

// --- what the code asks for ------------------------------------------------

function* sources(dir) {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry)
    if (statSync(path).isDirectory()) yield* sources(path)
    else if (/\.tsx?$/.test(entry) && !entry.endsWith('.test.ts')) yield path
  }
}

/** A key counts as present if it is there, is a plural form, or is a prefix
 *  the code builds onto at runtime (`t(`type.${token}`)`). */
const present = (key) =>
  reference.has(key) ||
  reference.has(`${key}_one`) ||
  reference.has(`${key}_other`) ||
  [...reference].some((known) => known.startsWith(`${key}.`))

const asked = new Set()
for (const path of sources(source)) {
  const text = readFileSync(path, 'utf8')
  // t('a.b') and t(`a.b.${x}`) — the second contributes its fixed prefix.
  for (const [, key] of text.matchAll(/\bt\(\s*'([a-zA-Z][\w.]*)'/g)) asked.add(key)
  for (const [, key] of text.matchAll(/\bt\(\s*`([a-zA-Z][\w.]*)\.\$\{/g)) asked.add(key)
}

for (const key of [...asked].sort()) {
  if (!present(key)) {
    console.error(`src: asks for a key no catalogue has: ${key}`)
    failed = true
  }
}

if (failed) process.exit(1)
console.log(
  `${catalogues.size} catalogue(s), ${reference.size} keys, ` +
    `${asked.size} asked for in the source, all present.`,
)
