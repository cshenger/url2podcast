export type TaskStatus = 'pending' | 'success' | 'failed'

export interface DialogueLine {
  role: 'host' | 'guest'
  content: string
  /** 该句在成片中的起始秒数，用于播放器实时定位文稿。 */
  start?: number
}

export interface SearchResult {
  title?: string
  url?: string
  content?: string
}

export interface SearchRecord {
  query: string
  results: SearchResult[]
}

export interface TaskSubmission {
  task_id: string
  status: 'pending'
  title?: string
}

export interface TaskSummary {
  task_id: string
  status: TaskStatus
  url: string
  title: string
  created_at: string
}

export interface PodcastTask {
  task_id: string
  status: TaskStatus
  url: string
  title: string
  enable_extend_discussion: boolean
  voice_host: string
  voice_guest: string
  dialogue_script: DialogueLine[]
  cover_prompt: string
  cover_image_path: string
  final_audio_path: string
  search_records: SearchRecord[]
  error_msg: string
  image_gen_error: string
  tts_error: string
  created_at: string
}

export interface UploadTaskPayload {
  enable_extend_discussion: boolean
  voice_host: string
  voice_guest: string
}

export interface CreateTaskPayload extends UploadTaskPayload {
  url: string
}
