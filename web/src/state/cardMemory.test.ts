import { describe, expect, it } from 'vitest'

import type { Contact } from '@/api/types'
import { forget, recall, remember } from './cardMemory'

const card = (filename: string, etag: string): Contact =>
  ({ book_id: 'b', filename, etag, display_name: filename }) as Contact

describe('the memory of opened cards', () => {
  it('hands a card back only for the ETag the list shows', () => {
    remember(card('a.vcf', '"1"'))
    expect(recall('b', 'a.vcf', '"1"')?.etag).toBe('"1"')
    // Changed somewhere since: the list now shows another ETag.
    expect(recall('b', 'a.vcf', '"2"')).toBeNull()
  })

  it('hands nothing back without an ETag to check against', () => {
    remember(card('c.vcf', '"1"'))
    expect(recall('b', 'c.vcf', undefined)).toBeNull()
  })

  it('forgets a card that was deleted', () => {
    remember(card('d.vcf', '"1"'))
    forget('b', 'd.vcf')
    expect(recall('b', 'd.vcf', '"1"')).toBeNull()
  })

  it('keeps the most recent two hundred, not everything ever opened', () => {
    remember(card('first.vcf', '"1"'))
    for (let n = 0; n < 200; n += 1) remember(card(`n${n}.vcf`, '"1"'))
    expect(recall('b', 'first.vcf', '"1"')).toBeNull()
    expect(recall('b', 'n199.vcf', '"1"')).not.toBeNull()
  })
})
