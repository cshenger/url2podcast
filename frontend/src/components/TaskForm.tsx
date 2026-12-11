import { useState, type FormEvent, type RefObject } from 'react'
import { Switch } from '@/components/ui/switch'
import { MAX_UPLOAD_BYTES, normalizeArticleUrl } from '@/lib/api'
import type { CreateTaskPayload, UploadTaskPayload } from '@/lib/types'
import {
  DEFAULT_GUEST_VOICE,
  DEFAULT_HOST_VOICE,
  VOICE_OPTIONS,
} from '@/lib/voices'

interface TaskFormProps {
  isSubmitting: boolean
  /** 提交阶段由页面层捕获的错误，例如后端未启动。 */
  submitError: string
  onSubmit: (payload: CreateTaskPayload) => Promise<void>
  onUpload: (file: File, payload: UploadTaskPayload) => Promise<void>
  formRef?: RefObject<HTMLFormElement | null>
}

type Source = 'url' | 'file'

/** 右仓的输入面板：粘贴地址或选择文稿、选两种音色、按下录制键。 */
export function TaskForm({
  isSubmitting,
  submitError,
  onSubmit,
  onUpload,
  formRef,
}: TaskFormProps) {
  const [source, setSource] = useState<Source>('url')
  const [url, setUrl] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [extendDiscussion, setExtendDiscussion] = useState(false)
  const [voiceHost, setVoiceHost] = useState(DEFAULT_HOST_VOICE)
  const [voiceGuest, setVoiceGuest] = useState(DEFAULT_GUEST_VOICE)
  const [error, setError] = useState('')

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')

    if (voiceHost === voiceGuest) {
      setError('主持人与嘉宾不能使用同一个音色，请选择两种不同的声音。')
      return
    }

    const payload: UploadTaskPayload = {
      enable_extend_discussion: extendDiscussion,
      voice_host: voiceHost,
      voice_guest: voiceGuest,
    }

    if (source === 'file') {
      if (!file) {
        setError('请先选择要上传的 PDF、Markdown 或 TXT 文件。')
        return
      }
      if (file.size > MAX_UPLOAD_BYTES) {
        setError(`文件不能超过 ${MAX_UPLOAD_BYTES / 1024 / 1024} MB。`)
        return
      }
      await onUpload(file, payload)
      return
    }

    let normalizedUrl: string
    try {
      normalizedUrl = normalizeArticleUrl(url)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '请输入有效的网页地址。')
      return
    }

    await onSubmit({ url: normalizedUrl, ...payload })
  }

  const message = error || submitError

  return (
    <>
      <div className="bay-head">
        <span className="engraved">INPUT</span>
        <span className="bay-head-zh">生成播客</span>
      </div>

      <form ref={formRef} className="deck-form" onSubmit={handleSubmit} noValidate>
        <div className="field field-source">
          <div className="source-tabs" aria-label="素材来源">
            <button
              type="button"
              className="source-tab"
              data-active={source === 'url' || undefined}
              aria-pressed={source === 'url'}
              onClick={() => {
                setSource('url')
                setError('')
              }}
              disabled={isSubmitting}
            >
              网页地址
            </button>
            <button
              type="button"
              className="source-tab"
              data-active={source === 'file' || undefined}
              aria-pressed={source === 'file'}
              onClick={() => {
                setSource('file')
                setError('')
              }}
              disabled={isSubmitting}
            >
              本地文件
            </button>
          </div>
        </div>

        {source === 'url' ? (
          <div className="field field-url">
            <label className="field-label" htmlFor="article-url">
              <span>文章地址</span>
              <span className="engraved">URL</span>
            </label>
            <input
              id="article-url"
              className="slot"
              type="url"
              inputMode="url"
              autoComplete="url"
              placeholder="https://example.com/article"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              aria-invalid={Boolean(message)}
              disabled={isSubmitting}
              required
            />
            <p className="field-hint">仅处理公网可访问的 HTTP/HTTPS 页面。</p>
          </div>
        ) : (
          <div className="field field-url">
            <label className="field-label" htmlFor="article-file">
              <span>文稿文件</span>
              <span className="engraved">FILE</span>
            </label>
            <input
              id="article-file"
              className="slot file-slot"
              type="file"
              accept=".pdf,.md,.markdown,.txt,application/pdf,text/markdown,text/plain"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              aria-invalid={Boolean(message)}
              disabled={isSubmitting}
            />
            <p className="field-hint">
              支持 PDF、Markdown、TXT，不超过 20 MB；PDF 仅提取文字层，扫描件需先 OCR。
            </p>
          </div>
        )}

        <div className="field">
          <label className="field-label" htmlFor="voice-host">
            <span>主持人音色</span>
            <span className="engraved">HOST</span>
          </label>
          <select
            id="voice-host"
            className="slot"
            value={voiceHost}
            onChange={(event) => setVoiceHost(event.target.value)}
            disabled={isSubmitting}
          >
            {VOICE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label className="field-label" htmlFor="voice-guest">
            <span>嘉宾音色</span>
            <span className="engraved">GUEST</span>
          </label>
          <select
            id="voice-guest"
            className="slot"
            value={voiceGuest}
            onChange={(event) => setVoiceGuest(event.target.value)}
            disabled={isSubmitting}
          >
            {VOICE_OPTIONS.map((option) => (
              <option
                key={option.value}
                value={option.value}
                disabled={option.value === voiceHost}
              >
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="field-toggle">
          <div className="field-toggle-text">
            <label className="field-label" htmlFor="extend-discussion">
              <span>扩展讨论</span>
            </label>
            <p className="field-hint">允许联网搜索补充背景资料，会消耗 Tavily 配额。</p>
          </div>
          <Switch
            id="extend-discussion"
            className="toggle"
            checked={extendDiscussion}
            onCheckedChange={setExtendDiscussion}
            disabled={isSubmitting}
            aria-label="启用扩展讨论"
          />
        </div>

        {message && (
          <p className="notice deck-error" role="alert">
            <span className="led" data-status="nosignal" aria-hidden="true" />
            <span>{message}</span>
          </p>
        )}

        <button className="rec-key" type="submit" disabled={isSubmitting}>
          <span className="rec-dot" aria-hidden="true" />
          {isSubmitting ? '正在提交…' : source === 'file' ? '用文件生成' : '生成播客'}
        </button>

        <p className="deck-foot">
          文稿、音频与封面会一起保存，完成后自动出现在中仓。
        </p>
      </form>

      <div className="deck-plate" aria-hidden="true">
        <span className="engraved">MODEL U2P-01</span>
        <span className="engraved">LOCAL · 7 DAYS</span>
      </div>
    </>
  )
}
