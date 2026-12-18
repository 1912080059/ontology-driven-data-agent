import { useState, useRef, useCallback, useMemo, KeyboardEvent } from 'react'
import { Send, Loader2, Square } from 'lucide-react'
import { useChatStore } from '../store'
import { INPUT_PLACEHOLDER } from '../branding'

interface Props {
  onSend: (text: string) => void
  onStop?: () => void
  disabled: boolean
}

export function InputBar({ onSend, onStop, disabled }: Props) {
  const [value, setValue] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const messages = useChatStore((s) => s.messages)

  // ↑/↓ 历史回填：historyIndex === null 表示未在浏览态；draft 暂存进入浏览态前的未发送文本
  const [historyIndex, setHistoryIndex] = useState<number | null>(null)
  const draftRef = useRef('')

  // 历史源：当前会话的用户消息（时间序），跳过连续重复
  const history = useMemo(() => {
    const out: string[] = []
    for (const m of messages) {
      if (m.role !== 'user' || !m.content.trim()) continue
      if (out[out.length - 1] !== m.content) out.push(m.content)
    }
    return out
  }, [messages])

  const resizeTextarea = () => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }

  const applyValue = (text: string) => {
    setValue(text)
    requestAnimationFrame(() => {
      const el = textareaRef.current
      if (!el) return
      el.setSelectionRange(el.value.length, el.value.length)
      resizeTextarea()
    })
  }

  const handleSend = useCallback(() => {
    const text = value.trim()
    if (!text || disabled) return
    onSend(text)
    setValue('')
    setHistoryIndex(null)
    draftRef.current = ''
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }
  }, [value, disabled, onSend])

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
      return
    }

    if (e.key === 'ArrowUp') {
      const el = e.currentTarget
      const firstNewline = el.value.indexOf('\n')
      const onFirstLine = firstNewline === -1 || el.selectionStart <= firstNewline
      if (!onFirstLine || history.length === 0) return

      e.preventDefault()
      if (historyIndex === null) {
        draftRef.current = value
        setHistoryIndex(history.length - 1)
        applyValue(history[history.length - 1])
      } else if (historyIndex > 0) {
        setHistoryIndex(historyIndex - 1)
        applyValue(history[historyIndex - 1])
      }
      // 已在最旧一条：保持不变
      return
    }

    if (e.key === 'ArrowDown') {
      if (historyIndex === null) return
      const el = e.currentTarget
      const lastNewline = el.value.lastIndexOf('\n')
      const onLastLine = lastNewline === -1 || el.selectionStart > lastNewline
      if (!onLastLine) return

      e.preventDefault()
      if (historyIndex < history.length - 1) {
        setHistoryIndex(historyIndex + 1)
        applyValue(history[historyIndex + 1])
      } else {
        // 越过最新一条：恢复草稿并退出浏览态
        setHistoryIndex(null)
        applyValue(draftRef.current)
        draftRef.current = ''
      }
    }
  }

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setValue(e.target.value)
    // 手动编辑即脱离浏览态
    if (historyIndex !== null) {
      setHistoryIndex(null)
      draftRef.current = ''
    }
  }

  const handleInput = () => {
    resizeTextarea()
  }

  return (
    <div className="flex-shrink-0 border-t border-[var(--app-line)] bg-white/90 px-4 py-3 backdrop-blur lg:px-6 lg:pb-4">
      <div className="mx-auto flex max-w-[920px] items-end gap-2.5">
        <div className="grid min-h-[54px] flex-1 grid-cols-[minmax(0,1fr)_auto] items-end gap-2 rounded-2xl border border-[var(--app-line-strong)] bg-white px-3.5 py-2 shadow-[0_8px_24px_-20px_rgba(15,70,60,0.55)] transition-all focus-within:border-[#0f766e] focus-within:ring-2 focus-within:ring-[#0f766e]/15">
          <textarea
            ref={textareaRef}
            value={value}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
            onInput={handleInput}
            placeholder={INPUT_PLACEHOLDER}
            disabled={disabled}
            rows={1}
            className="max-h-40 w-full resize-none bg-transparent py-1.5 text-sm leading-6 text-[var(--app-text)] placeholder-[var(--app-subtle)] focus:outline-none disabled:opacity-50"
          />
          <div className="mb-1 hidden h-7 select-none items-center rounded-lg px-1 text-[11px] font-medium text-[var(--app-subtle)] sm:inline-flex">
            Enter 发送 · Shift+Enter 换行
          </div>
        </div>
        <button
          onClick={disabled && onStop ? onStop : handleSend}
          disabled={!disabled && !value.trim()}
          className={`flex h-[54px] w-[54px] flex-shrink-0 items-center justify-center rounded-2xl text-white shadow-[0_8px_18px_-10px_rgba(15,118,110,0.9)] transition-all hover:-translate-y-px active:translate-y-px ${
            disabled && onStop
              ? 'bg-gradient-to-br from-[#c85555] to-[#a83636] hover:brightness-105'
              : 'bg-gradient-to-br from-[#12857b] to-[#0b5f59] hover:brightness-105 disabled:from-[#a9d6cf] disabled:to-[#9fcfc6] disabled:shadow-none'
          }`}
          title={disabled && onStop ? '请求停止（进行中调用需返回后停止）' : '发送'}
          aria-label={disabled && onStop ? '请求停止当前运行' : '发送'}
        >
          {disabled && onStop
            ? <Square className="h-4 w-4 fill-current" />
            : disabled
              ? <Loader2 className="h-4 w-4 animate-spin" />
              : <Send className="h-4 w-4" />
          }
        </button>
      </div>
    </div>
  )
}
