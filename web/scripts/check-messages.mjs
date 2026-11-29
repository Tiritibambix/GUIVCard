// Every catalogue must carry exactly the same keys. A missing one silently
// falls back to English, which is how a half-translated interface ships
// without anyone noticing.
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

const dir = new URL('../src/i18n/', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')
const files = readdirSync(dir).filter((name) => name.endsWith('.json'))

const flatten = (value, prefix = '') =>
  Object.entries(value).flatMap(([key, child]) =>
    child && typeof child === 'object'
      ? flatten(child, `${prefix}${key}.`)
      : [`${prefix}${key}`],
  )

const catalogues = new Map(
  files.map((name) => [
    name,
    new Set(flatten(JSON.parse(readFileSync(join(dir, name), 'utf8')))),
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
  const missing = [...reference].filter((key) => !keys.has(key))
  const extra = [...keys].filter((key) => !reference.has(key))
  for (const key of missing) {
    console.error(`${name}: missing ${key}`)
    failed = true
  }
  for (const key of extra) {
    console.error(`${name}: unknown ${key}`)
    failed = true
  }
}

if (failed) process.exit(1)
console.log(`${catalogues.size} catalogue(s), ${reference.size} keys, all present.`)
