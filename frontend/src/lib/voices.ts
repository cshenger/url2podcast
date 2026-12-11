export interface VoiceOption {
  value: string
  label: string
}

/** 常用的 Edge TTS 中文音色（zh-CN）。 */
export const VOICE_OPTIONS: VoiceOption[] = [
  { value: 'zh-CN-XiaoxiaoNeural', label: '晓晓 · 女声' },
  { value: 'zh-CN-XiaoyiNeural', label: '晓伊 · 女声' },
  { value: 'zh-CN-XiaoniNeural', label: '晓妮 · 女声（陕西）' },
  { value: 'zh-CN-XiaobeiNeural', label: '晓北 · 女声（辽宁）' },
  { value: 'zh-CN-YunyangNeural', label: '云扬 · 男声（新闻）' },
  { value: 'zh-CN-YunxiNeural', label: '云希 · 男声（少年）' },
  { value: 'zh-CN-YunjianNeural', label: '云健 · 男声（浑厚）' },
  { value: 'zh-CN-YunxiaNeural', label: '云夏 · 男声（少年音）' },
]

export const DEFAULT_HOST_VOICE = VOICE_OPTIONS[0].value
export const DEFAULT_GUEST_VOICE = 'zh-CN-YunyangNeural'
