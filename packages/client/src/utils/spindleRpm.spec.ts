import { describe, expect, it } from 'vitest'
import { validSpindleRpm } from './spindleRpm'

describe('validSpindleRpm (POCKET-R9b, D26: no default spindle speed)', () => {
  it('accepts a typed speed above 0', () => {
    expect(validSpindleRpm(12000)).toBe(12000)
    expect(validSpindleRpm('9000')).toBe(9000)
    expect(validSpindleRpm(12000.4)).toBe(12000.4)
  })

  it.each(['', null, undefined, 0, -1, 'abc', Number.NaN, Number.POSITIVE_INFINITY])(
    'refuses %p',
    (v) => {
      expect(validSpindleRpm(v)).toBeNull()
    },
  )
})
