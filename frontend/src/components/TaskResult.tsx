import { useState } from 'react'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Transcript } from '@/components/Transcript'
import type { PodcastTask } from '@/lib/types'
import type { RadioState } from '@/lib/useRadio'

interface TaskResultProps {
  task: PodcastTask
  radio: RadioState
  onReset: () => void
}

function formatDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

export function TaskResult({ task, radio, onReset }: TaskResultProps) {
  const [copied, setCopied] = useState(false)
  const hasAudio = Boolean(task.final_audio_path)
  const hasScript = task.dialogue_script.length > 0
  const hasSearch = task.search_records.length > 0

  async function copyTaskId() {
    try {
      await navigator.clipboard.writeText(task.task_id)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  return (
    <Tabs className="band-tabs" defaultValue="script">
      <TabsList aria-label="播客结果分类">
        <TabsTrigger value="script">对话稿</TabsTrigger>
        <TabsTrigger value="research">补充资料</TabsTrigger>
        <TabsTrigger value="details">任务信息</TabsTrigger>
      </TabsList>

      <div className="display">
        <TabsContent value="script" className="transcript-panel">
          {hasScript ? (
            <Transcript
              lines={task.dialogue_script}
              currentTime={radio.currentTime}
              onSeek={radio.seek}
            />
          ) : (
            <p className="display-text">本任务没有对话稿。</p>
          )}

          {!hasAudio && <p className="display-text">本任务没有可播放的音频。</p>}

          {task.image_gen_error && (
            <p className="notice">
              <span className="led" data-status="nosignal" aria-hidden="true" />
              <span>封面：{task.image_gen_error}</span>
            </p>
          )}
          {task.tts_error && (
            <p className="notice">
              <span className="led" data-status="nosignal" aria-hidden="true" />
              <span>语音：{task.tts_error}</span>
            </p>
          )}
        </TabsContent>

        <TabsContent value="research">
          {hasSearch ? (
            task.search_records.map((record, index) => (
              <details className="record" key={`${record.query}-${index}`}>
                <summary>{record.query}</summary>
                <div className="record-links">
                  {(record.results ?? []).map((result, resultIndex) => (
                    <div className="record-link" key={`${result.url}-${resultIndex}`}>
                      {result.url ? (
                        <a href={result.url} rel="noreferrer" target="_blank">
                          {result.title || result.url}
                        </a>
                      ) : (
                        <span>{result.title || '未命名资料'}</span>
                      )}
                      {result.content && <p className="display-text">{result.content}</p>}
                    </div>
                  ))}
                </div>
              </details>
            ))
          ) : (
            <p className="display-text">
              本次任务没有补充搜索资料。可在提交时打开“扩展讨论”。
            </p>
          )}
        </TabsContent>

        <TabsContent value="details">
          <dl className="facts">
            <dt>播客标题</dt>
            <dd className="wide">{task.title || '—'}</dd>
            <dt>任务编号</dt>
            <dd className="mono">{task.task_id}</dd>
            <dt>创建时间</dt>
            <dd>{formatDate(task.created_at)}</dd>
            <dt>扩展讨论</dt>
            <dd>{task.enable_extend_discussion ? '已开启' : '未开启'}</dd>
            <dt>主持人音色</dt>
            <dd className="mono">{task.voice_host || '—'}</dd>
            <dt>嘉宾音色</dt>
            <dd className="mono">{task.voice_guest || '—'}</dd>
            <dt>文章地址</dt>
            <dd className="wide">
              <a className="text-link" href={task.url} rel="noreferrer" target="_blank">
                {task.url}
              </a>
            </dd>
            <dt>音频文件</dt>
            <dd className="mono wide">{task.final_audio_path || '—'}</dd>
            <dt>封面文件</dt>
            <dd className="mono wide">{task.cover_image_path || '—'}</dd>
          </dl>

          <div className="display-actions">
            <button type="button" className="soft-key" onClick={copyTaskId}>
              {copied ? '已复制' : '复制任务编号'}
            </button>
            <button type="button" className="soft-key" onClick={onReset}>
              新建任务
            </button>
          </div>
        </TabsContent>
      </div>
    </Tabs>
  )
}
