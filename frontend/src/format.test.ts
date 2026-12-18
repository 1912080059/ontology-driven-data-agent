import { describe, expect, it } from 'vitest'
import { formatDuration } from './format'

describe('formatDuration', () => {
  it.each([
    [undefined, '0ms'],
    [0, '0ms'],
    [72, '72ms'],
    [999, '999ms'],
    [1000, '1.0s'],
    [10234, '10.2s'],
  ])('formats %s as %s', (value, expected) => {
    expect(formatDuration(value)).toBe(expected)
  })
})