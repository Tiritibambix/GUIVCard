import { describe, expect, it } from 'vitest'

import { addressLines, mailtoHref, telHref, webHref } from './links'

/** A card is data from somewhere else: another client wrote it, it synced
 *  through a server, and none of it is trustworthy. These pin the allowlist. */

describe('webHref', () => {
  it('links http and https', () => {
    expect(webHref('https://example.org')).toBe('https://example.org')
    expect(webHref('http://example.org/a?b=c#d')).toBe('http://example.org/a?b=c#d')
    expect(webHref('HTTPS://EXAMPLE.ORG')).toBe('HTTPS://EXAMPLE.ORG')
  })

  it('assumes https for the bare host people actually type', () => {
    expect(webHref('example.org')).toBe('https://example.org')
    expect(webHref('  example.org/path  ')).toBe('https://example.org/path')
  })

  it('refuses to link any other scheme', () => {
    // The whole reason this function exists.
    expect(webHref('javascript:alert(1)')).toBeNull()
    expect(webHref('JaVaScRiPt:alert(1)')).toBeNull()
    expect(webHref('data:text/html,<script>alert(1)</script>')).toBeNull()
    expect(webHref('vbscript:msgbox(1)')).toBeNull()
    expect(webHref('file:///etc/passwd')).toBeNull()
    // Not dangerous, but not a web link either: shown as text.
    expect(webHref('mailto:a@b.example')).toBeNull()
    expect(webHref('tel:+33600000000')).toBeNull()
  })

  it('has nothing to link for an empty value', () => {
    expect(webHref('')).toBeNull()
    expect(webHref('   ')).toBeNull()
  })
})

describe('mailtoHref', () => {
  it('links a plausible address', () => {
    expect(mailtoHref('ada@example.org')).toBe('mailto:ada%40example.org')
  })

  it('refuses anything that could smuggle a header into a draft', () => {
    // A newline in a mailto turns the rest into extra headers.
    expect(mailtoHref('a@b.example\nbcc:victim@example.org')).toBeNull()
    expect(mailtoHref('a@b.example subject=hi')).toBeNull()
    expect(mailtoHref('<a@b.example>')).toBeNull()
  })

  it('refuses what is not an address at all', () => {
    expect(mailtoHref('not-an-address')).toBeNull()
    expect(mailtoHref('')).toBeNull()
  })
})

describe('telHref', () => {
  it('keeps only what a dialler understands', () => {
    expect(telHref('+33 6 00 00 00 01')).toBe('tel:+33600000001')
    expect(telHref('(01) 555-0100')).toBe('tel:015550100')
  })

  it('has nothing to dial for a value with no digits', () => {
    expect(telHref('')).toBeNull()
    expect(telHref('n/a')).toBeNull()
    expect(telHref('+')).toBeNull()
  })
})

describe('addressLines', () => {
  const empty = {
    box: '', extended: '', street: '', city: '', region: '', postal: '', country: '',
  }

  it('reads in postal order, postal code before city', () => {
    expect(
      addressLines({
        ...empty,
        box: 'PO Box 42',
        extended: 'Apt 7',
        street: '1 rue de la Paix',
        postal: '75001',
        city: 'Paris',
        region: 'Ile-de-France',
        country: 'France',
      }),
    ).toEqual([
      'PO Box 42',
      'Apt 7',
      '1 rue de la Paix',
      '75001 Paris',
      'Ile-de-France',
      'France',
    ])
  })

  it('leaves out the components a card did not fill in', () => {
    expect(addressLines({ ...empty, city: 'Paris', country: 'France' })).toEqual([
      'Paris',
      'France',
    ])
  })

  it('has no lines for an address with nothing in it', () => {
    expect(addressLines(empty)).toEqual([])
  })
})
