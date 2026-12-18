import { fireEvent, render, screen, cleanup } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { buildCsv, QueryResults } from './QueryResults'

afterEach(cleanup)

it('shows all 24 rows across local pages, preserving sources without another request', () => {
  render(<QueryResults table={{ result_id: 'R1', columns: ['id', '__source_order_id'], row_count: 24,
    rows: Array.from({ length: 24 }, (_, i) => ({ id: `SO-${i}`, __source_order_id: `source-${i}` })) }} />)
  expect(screen.getByText('查询结果 · 本次返回 24 条')).toBeTruthy()
  expect(screen.getByText('SO-19')).toBeTruthy()
  expect(screen.queryByText('SO-23')).toBeNull()
  fireEvent.click(screen.getByText('下一页'))
  expect(screen.getByText('SO-23')).toBeTruthy()
  expect(screen.queryByText('SO-19')).toBeNull()
  expect(screen.queryByText('source-23')).toBeNull()
  fireEvent.click(screen.getByLabelText('显示来源字段'))
  expect(screen.getByText('source-23')).toBeTruthy()
})

it('does not present a limited result as all database matches and escapes values', () => {
  render(<QueryResults table={{ result_id: 'R2', columns: ['name'], row_count: 1, possibly_more: true,
    rows: [{ name: '<script>unsafe()</script>' }] }} />)
  expect(screen.getByText('已达到本次查询上限，数据库中可能还有更多匹配记录。')).toBeTruthy()
  expect(screen.getByText('<script>unsafe()</script>')).toBeTruthy()
  expect(document.querySelector('script')).toBeNull()
})

it('builds RFC 4180 CSV with headers and escaped commas, quotes and nulls', () => {
  expect(buildCsv(['name', 'note', 'qty'], [
    { name: 'A,B', note: 'say "hi"', qty: 2 },
    { name: null, note: 'line1\nline2', qty: undefined },
  ])).toBe('name,note,qty\r\n"A,B","say ""hi""",2\r\n,"line1\nline2",')
})

it('exports the visible columns to a CSV download and hides source columns by default', async () => {
  const createObjectURL = vi.fn((_blob: Blob) => 'blob:mock-url')
  const revokeObjectURL = vi.fn()
  const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const originalCreate = URL.createObjectURL
  const originalRevoke = URL.revokeObjectURL
  Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, configurable: true, writable: true })
  Object.defineProperty(URL, 'revokeObjectURL', { value: revokeObjectURL, configurable: true, writable: true })

  try {
    render(<QueryResults table={{ result_id: 'R3', columns: ['id', 'name', '__source_x'], row_count: 2, rows: [
      { id: 1, name: '甲', __source_x: 'src-1' },
      { id: 2, name: '乙', __source_x: 'src-2' },
    ] }} />)
    fireEvent.click(screen.getByText('导出 CSV'))

    expect(createObjectURL).toHaveBeenCalledTimes(1)
    const blob = createObjectURL.mock.calls[0][0]
    const text = await blob.text()
    expect(text).toBe('id,name\r\n1,甲\r\n2,乙')
    // 文件带 UTF-8 BOM，Excel 直接打开中文不乱码
    expect(blob.size).toBe(new TextEncoder().encode('\ufeffid,name\r\n1,甲\r\n2,乙').length)
    expect(anchorClick).toHaveBeenCalledTimes(1)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-url')
    expect(screen.getByText('已导出')).toBeTruthy()
  } finally {
    anchorClick.mockRestore()
    Object.defineProperty(URL, 'createObjectURL', { value: originalCreate, configurable: true, writable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: originalRevoke, configurable: true, writable: true })
  }
})