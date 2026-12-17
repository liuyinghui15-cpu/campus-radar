import { validInstant } from './personal-time'

export interface Suggestion {
  item_id: string
  reason: string
  proposed_start_at: string | null
  proposed_end_at: string | null
  review_reasons: string[]
}
export interface Citation { source_id: string; quote: string }
export interface AssistantReply {
  response_kind?: 'greeting'
  answer?: string
  citations?: Citation[]
  suggestions: Suggestion[]
  warnings: string[]
  data_mode: 'fixture' | 'real'
}
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(entry => typeof entry === 'string')
const id = (value: unknown): value is string => typeof value === 'string' && value.trim().length > 0
export const GREETING_ANSWER = '你好，我是 Muse。你可以告诉我事项名称和想了解的问题，例如「校园创意讲座在哪举行」；也可以点击「查看推荐事项」寻找相关来信。'

/** Only this fixed onboarding text can bypass factual citation verification. */
export function isGreetingReply(value: AssistantReply): boolean {
  return value.response_kind === 'greeting' && value.answer === GREETING_ANSWER &&
    value.citations?.length === 0 && value.suggestions.length === 0 && value.warnings.length === 0
}

export function validateAssistantReply(value: unknown, kind: 'chat' | 'recommend'): AssistantReply {
  if (!object(value) || (value.data_mode !== 'fixture' && value.data_mode !== 'real') ||
      !strings(value.warnings) || !Array.isArray(value.suggestions)) {
    throw new Error('助理响应格式无效，无法展示建议')
  }
  const seen = new Set<string>()
  for (const suggestion of value.suggestions) {
    if (!object(suggestion) || !id(suggestion.item_id) || seen.has(suggestion.item_id) ||
        typeof suggestion.reason !== 'string' || !strings(suggestion.review_reasons) ||
        !(suggestion.proposed_start_at === null || validInstant(suggestion.proposed_start_at)) ||
        !(suggestion.proposed_end_at === null || validInstant(suggestion.proposed_end_at)) ||
        (typeof suggestion.proposed_start_at === 'string' && typeof suggestion.proposed_end_at === 'string' &&
          Date.parse(suggestion.proposed_start_at) >= Date.parse(suggestion.proposed_end_at))) {
      throw new Error('助理建议缺少有效事项、时间或待确认信息')
    }
    seen.add(suggestion.item_id)
  }
  if (kind === 'chat' && (typeof value.answer !== 'string' || !value.answer.trim() || !Array.isArray(value.citations) ||
      !value.citations.every(citation => object(citation) && id(citation.source_id) && typeof citation.quote === 'string' && citation.quote.trim().length > 0))) {
    throw new Error('助理回复缺少有效答案或引文来源')
  }
  if (value.response_kind !== undefined && (kind !== 'chat' || !isGreetingReply(value as unknown as AssistantReply))) {
    throw new Error('助理问候响应格式无效')
  }
  return value as unknown as AssistantReply
}

/** Suggested time is never substituted for the current source-derived item interval. */
export function proposalDiffers(suggestion: Suggestion, item: { start: string | null; end: string | null }) {
  return (suggestion.proposed_start_at !== null && (!item.start || Date.parse(suggestion.proposed_start_at) !== Date.parse(item.start))) ||
    (suggestion.proposed_end_at !== null && (!item.end || Date.parse(suggestion.proposed_end_at) !== Date.parse(item.end)))
}
