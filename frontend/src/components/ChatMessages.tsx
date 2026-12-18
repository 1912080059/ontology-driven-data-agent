import { useEffect, useRef } from 'react'
import { ArrowUpRight, Database, Network, Search, ShieldCheck, Sparkles, Workflow } from 'lucide-react'
import { ChatMessage } from '../types'
import { MessageBubble } from './MessageBubble'
import { APP_NAME, FALLBACK_EXAMPLES } from '../branding'

interface Props {
  messages: ChatMessage[]
  isLoading: boolean
  onExampleClick?: (example: string) => void
  onRetry?: (messageId: string) => void
  ontologyBadge?: string
  examples?: string[]
  objectTypesCount?: number
}

const CAPABILITIES = [
  {
    icon: Search,
    title: '本体路径检索',
    desc: '在本体中定位对象与关系路径，返回 path_id 句柄',
    tone: 'bg-[var(--app-green-soft)] text-[var(--app-green)]',
  },
  {
    icon: Database,
    title: '确定性 SQL 编译',
    desc: '按本体字段映射编译 JOIN，模型不直接写 SQL',
    tone: 'bg-[var(--app-blue-soft)] text-[var(--app-blue)]',
  },
  {
    icon: ShieldCheck,
    title: '受控业务写入',
    desc: '写操作收敛到 Action 链路，高危写需二次确认',
    tone: 'bg-[var(--app-amber-soft)] text-[var(--app-amber)]',
  },
  {
    icon: Workflow,
    title: '运行控制审计',
    desc: '配额、时限、在途调用与 Token 费用全程可见',
    tone: 'bg-[#efe9f8] text-[#6b4fa0]',
  },
]

export function ChatMessages({ messages, isLoading, onExampleClick, onRetry, ontologyBadge, examples, objectTypesCount }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null)
  const exampleList = examples && examples.length > 0 ? examples : FALLBACK_EXAMPLES

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  if (messages.length === 0) {
    return (
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 scrollbar-thin lg:px-6">
        <div className="mx-auto grid max-w-[920px] gap-5">
          <section className="relative overflow-hidden rounded-2xl border border-[var(--app-line)] bg-white p-6 shadow-[0_18px_40px_-28px_rgba(15,70,60,0.45)] lg:p-7">
            <div className="hero-grid pointer-events-none absolute inset-0 opacity-70" aria-hidden="true" />
            <div className="pointer-events-none absolute -right-24 -top-28 h-72 w-72 rounded-full bg-[radial-gradient(circle,rgba(15,118,110,0.18),transparent_68%)]" aria-hidden="true" />
            <div className="pointer-events-none absolute -bottom-32 -left-16 h-64 w-64 rounded-full bg-[radial-gradient(circle,rgba(44,95,163,0.12),transparent_68%)]" aria-hidden="true" />
            <div className="relative">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-[#0f766e] to-[#2c5fa3] px-2.5 py-1 text-[11px] font-semibold text-white shadow-sm">
                  <Sparkles className="h-3 w-3" aria-hidden="true" />
                  Ontology-Driven Agent
                </span>
                {ontologyBadge && (
                  <span className="inline-flex h-6 items-center rounded-full border border-[#bfe2db] bg-[var(--app-green-soft)] px-2.5 text-xs font-semibold text-[#0f766e]">
                    {ontologyBadge}
                  </span>
                )}
              </div>
              <h2 className="mt-4 text-2xl font-extrabold tracking-tight text-[var(--app-text)] lg:text-[28px]">
                用自然语言，问清供应链数据
              </h2>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--app-muted)]">
                {APP_NAME} 先在本体中检索对象与关系路径，再把路径确定性编译为 SQL；LLM 自主编排语义检索、数据查询、结果处理与业务动作，每一步工具调用、配额与费用都可以在右侧审计。
              </p>
              <div className="mt-5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-xl border border-[var(--app-line)] bg-white/80 px-3 py-2.5">
                  <div className="text-[11px] font-medium text-[var(--app-subtle)]">本体对象类</div>
                  <div className="mt-0.5 text-lg font-extrabold tabular-nums text-[var(--app-text)]">{objectTypesCount ?? '—'}</div>
                </div>
                <div className="rounded-xl border border-[var(--app-line)] bg-white/80 px-3 py-2.5">
                  <div className="text-[11px] font-medium text-[var(--app-subtle)]">查询方式</div>
                  <div className="mt-0.5 text-[13px] font-bold text-[var(--app-text)]">自然语言 → SQL</div>
                </div>
                <div className="rounded-xl border border-[var(--app-line)] bg-white/80 px-3 py-2.5">
                  <div className="text-[11px] font-medium text-[var(--app-subtle)]">执行模式</div>
                  <div className="mt-0.5 text-[13px] font-bold text-[var(--app-text)]">LLM 自主编排</div>
                </div>
                <div className="rounded-xl border border-[var(--app-line)] bg-white/80 px-3 py-2.5">
                  <div className="text-[11px] font-medium text-[var(--app-subtle)]">过程可见</div>
                  <div className="mt-0.5 text-[13px] font-bold text-[var(--app-text)]">Trace + 图谱</div>
                </div>
              </div>
            </div>
          </section>

          <section>
            <div className="mb-2 flex items-center justify-between px-1">
              <h3 className="text-xs font-bold uppercase tracking-[0.12em] text-[var(--app-subtle)]">试试这些问题</h3>
              <span className="text-[11px] text-[var(--app-subtle)]">点击即可发送</span>
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              {exampleList.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => onExampleClick?.(s)}
                  className="group flex items-center justify-between gap-3 rounded-xl border border-[var(--app-line)] bg-white px-3.5 py-3 text-left text-[13px] font-medium text-[var(--app-text)] shadow-[0_1px_2px_rgba(19,32,26,0.03)] transition-all hover:-translate-y-px hover:border-[#9fcfc6] hover:bg-[var(--app-green-soft)] hover:text-[#0b5f59] hover:shadow-[0_8px_20px_-14px_rgba(15,118,110,0.6)]"
                >
                  <span className="min-w-0">{s}</span>
                  <ArrowUpRight className="h-3.5 w-3.5 flex-shrink-0 text-[var(--app-subtle)] transition-colors group-hover:text-[#0f766e]" aria-hidden="true" />
                </button>
              ))}
            </div>
          </section>

          <section className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {CAPABILITIES.map((item) => {
              const Icon = item.icon
              return (
                <div key={item.title} className="rounded-xl border border-[var(--app-line)] bg-white/80 p-3.5">
                  <div className={`grid h-8 w-8 place-items-center rounded-lg ${item.tone}`}>
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div className="mt-2.5 text-[13px] font-bold text-[var(--app-text)]">{item.title}</div>
                  <div className="mt-1 text-xs leading-5 text-[var(--app-muted)]">{item.desc}</div>
                </div>
              )
            })}
          </section>

          <p className="px-1 text-center text-[11px] text-[var(--app-subtle)]">
            Enter 发送 · Shift + Enter 换行 · ↑ / ↓ 回溯历史提问
          </p>
        </div>
      </div>
    )
  }

  const lastMsg = messages[messages.length - 1]
  const showLoadingBubble = isLoading && lastMsg?.role !== 'assistant'

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 scrollbar-thin lg:px-6">
      <div className="mx-auto max-w-[920px] space-y-4">
        {messages.map((msg) => (
          <MessageBubble key={msg.id} message={msg} onRetry={onRetry} retryDisabled={isLoading} />
        ))}

        {/* 在用户消息后、assistant 消息出现前显示临时加载泡 */}
        {showLoadingBubble && (
          <div className="flex items-center gap-3 rounded-2xl border border-[var(--app-line)] bg-white/90 p-4 shadow-[0_8px_24px_-20px_rgba(19,32,26,0.5)]">
            <div className="grid h-8 w-8 place-items-center rounded-xl bg-gradient-to-br from-[#12857b] to-[#2c5fa3] text-white">
              <Sparkles className="h-4 w-4 animate-pulse" aria-hidden="true" />
            </div>
            <div className="flex items-center gap-2 text-sm text-[var(--app-muted)]">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#0f766e]" />
              正在创建执行链路…
            </div>
          </div>
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  )
}