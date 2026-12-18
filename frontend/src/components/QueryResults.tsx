import { useState } from 'react'
import { ChevronLeft, ChevronRight, Download, Table2 } from 'lucide-react'
import { QueryResultTable } from '../types'

const PAGE_SIZE = 20
const LABELS: Record<string, string> = {
  id: '编号', name: '名称', order_date: '订单日期', promised_date: '承诺交付日期',
  required_date: '需求日期', total_amount: '订单金额', status: '状态', priority: '优先级',
  company_id: '企业编号', company_name: '企业名称', quantity: '数量',
}

function cell(value: unknown): string {
  if (value === null || value === undefined) return '—'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

function csvCell(value: unknown): string {
  if (value === null || value === undefined) return ''
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value)
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

/** 把查询结果表格导出为 CSV 文本（含表头，保留原始列名）。 */
export function buildCsv(columns: string[], rows: Record<string, unknown>[]): string {
  const lines = [columns.map(csvCell).join(',')]
  for (const row of rows) {
    lines.push(columns.map((key) => csvCell(row[key])).join(','))
  }
  return lines.join('\r\n')
}

export function QueryResults({ table }: { table: QueryResultTable }) {
  const [page, setPage] = useState(0)
  const [sources, setSources] = useState(false)
  const [exported, setExported] = useState(false)
  const pages = Math.max(1, Math.ceil(table.rows.length / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const columns = table.columns.filter((key) => sources || !key.startsWith('__source_'))
  const hasSources = table.columns.some((key) => key.startsWith('__source_'))
  const rows = table.rows.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)

  const handleExport = () => {
    const csv = `\ufeff${buildCsv(columns, table.rows)}`
    try {
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `query-${table.result_id}.csv`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
      setExported(true)
      window.setTimeout(() => setExported(false), 2000)
    } catch {
      setExported(false)
    }
  }

  return (
    <section className="overflow-hidden rounded-xl border border-[var(--app-line)] bg-white" aria-label="查询结果表格">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--app-line)] bg-[#f7faf7] px-3 py-2 text-xs">
        <strong className="flex items-center gap-1.5 text-[var(--app-text)]">
          <Table2 className="h-3.5 w-3.5 text-[var(--app-green)]" aria-hidden="true" />
          查询结果 · 本次返回 {table.row_count} 条
        </strong>
        <div className="flex flex-wrap items-center gap-2.5">
          {hasSources && (
            <label className="flex items-center gap-1 text-[var(--app-muted)]">
              <input type="checkbox" checked={sources} onChange={(e) => setSources(e.target.checked)} />显示来源字段
            </label>
          )}
          <button
            type="button"
            onClick={handleExport}
            className="inline-flex items-center gap-1 rounded-lg border border-[var(--app-line)] bg-white px-2 py-1 text-[11px] font-semibold text-[var(--app-muted)] transition-colors hover:border-[var(--app-line-strong)] hover:text-[var(--app-text)]"
            title="把当前查询结果导出为 CSV 文件"
          >
            <Download className="h-3 w-3" aria-hidden="true" />
            {exported ? '已导出' : '导出 CSV'}
          </button>
        </div>
      </div>
      {table.possibly_more && (
        <p className="border-b border-amber-100 bg-amber-50 px-3 py-2 text-xs text-amber-700">已达到本次查询上限，数据库中可能还有更多匹配记录。</p>
      )}
      <div className="max-h-[340px] overflow-auto scrollbar-thin">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="sticky top-0 z-10 bg-[#f3f7f3] shadow-[inset_0_-1px_0_var(--app-line)]">
            <tr>{columns.map((key) =>
              <th key={key} scope="col" title={key} className="whitespace-nowrap px-3 py-2 font-semibold text-[var(--app-muted)]">{LABELS[key] ?? key}</th>,
            )}</tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr><td colSpan={Math.max(columns.length, 1)} className="px-3 py-6 text-center text-[var(--app-subtle)]">查询未返回数据行</td></tr>
            )}
            {rows.map((row, index) =>
              <tr key={`${current}-${index}`} className="border-b border-slate-100 last:border-0 hover:bg-[#f7faf7]">
                {columns.map((key) => <td key={key} className="max-w-md whitespace-pre-wrap break-words px-3 py-2 text-[var(--app-text)]">{cell(row[key])}</td>)}
              </tr>,
            )}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-[var(--app-line)] bg-[#fbfdfb] px-3 py-2 text-[11px] text-[var(--app-subtle)]">
        <span>共 {table.row_count} 条 · 每页 {PAGE_SIZE} 条</span>
        {pages > 1 && (
          <div className="flex items-center gap-2 text-xs text-[var(--app-muted)]">
            <button
              type="button"
              disabled={current === 0}
              onClick={() => setPage(current - 1)}
              className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 transition-colors hover:bg-[var(--app-soft)] disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />上一页
            </button>
            <span className="tabular-nums text-[var(--app-subtle)]">{current + 1} / {pages}</span>
            <button
              type="button"
              disabled={current === pages - 1}
              onClick={() => setPage(current + 1)}
              className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 transition-colors hover:bg-[var(--app-soft)] disabled:opacity-40"
            >
              下一页<ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    </section>
  )
}