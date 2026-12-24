import { validInstant } from './personal-time'

export interface Suggestion {
  item_id: string
  reason: string
  proposed_start_at: string | null
  proposed_end_at: string | null
  review_reasons: string[]
  citations?: Citation[]
}
export interface Citation { source_id: string; quote: string }
export interface AssistantReply {
  response_kind?: 'greeting'
  answer?: string
  citations?: Citation[]
  suggestions: Suggestion[]
  warnings: string[]
  data_mode: 'fixture' | 'real'
  ranking?: {
    requested_mode: 'rule' | 'model'
    used_mode: 'rule' | 'model'
    status: 'rule' | 'model' | 'fallback_unavailable' | 'fallback_timeout' | 'fallback_invalid_response' | 'fallback_insufficient_evidence'
  }
}
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(entry => typeof entry === 'string')
const id = (value: unknown): value is string => typeof value === 'string' && value.trim().length > 0
const citations = (value: unknown): value is Citation[] => Array.isArray(value) && value.every(citation =>
  object(citation) && id(citation.source_id) && typeof citation.quote === 'string' && citation.quote.trim().length > 0)
export const GREETING_ANSWER = '你好，我是 Muse。你可以告诉我事项名称和想了解的问题，例如「校园创意讲座在哪举行」；也可以点击「查看推荐事项」寻找相关来信。'

/** Only this fixed onboarding text can bypass factual citation verification. */
export function isGreetingReply(value: AssistantReply): boolean {
  return value.response_kind === 'greeting' && value.answer === GREETING_ANSWER &&
    value.citations?.length === 0 && value.suggestions.length === 0 && value.warnings.length === 0
}

export function validateAssistantReply(
  value: unknown,
  kind: 'chat' | 'recommend',
  requestedRankingMode?: 'rule' | 'model',
): AssistantReply {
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
  if (requestedRankingMode && (!object(value.ranking) || value.ranking.requested_mode !== requestedRankingMode)) {
    throw new Error(requestedRankingMode === 'model'
      ? '服务未确认本次模型重排请求，结果暂不展示。请检查服务版本或重试。'
      : '推荐排序状态与本次请求不一致，结果暂不展示。')
  }
  if (value.ranking !== undefined) {
    const ranking = value.ranking
    if (kind !== 'recommend' || !object(ranking) || !['rule', 'model'].includes(String(ranking.requested_mode)) ||
        !['rule', 'model'].includes(String(ranking.used_mode)) ||
        !(ranking.status === 'rule' && ranking.requested_mode === 'rule' && ranking.used_mode === 'rule' ||
          ranking.status === 'model' && ranking.requested_mode === 'model' && ranking.used_mode === 'model' ||
          ['fallback_unavailable', 'fallback_timeout', 'fallback_invalid_response', 'fallback_insufficient_evidence'].includes(String(ranking.status)) &&
          ranking.requested_mode === 'model' && ranking.used_mode === 'rule')) {
      throw new Error('推荐排序状态无效')
    }
    if (ranking.used_mode === 'model' && (!citations(value.citations) || !value.citations.length ||
        !value.suggestions.every(suggestion => object(suggestion) && citations(suggestion.citations) &&
          suggestion.citations.length > 0 && suggestion.citations.some(citation => citation.quote === suggestion.reason) &&
          suggestion.citations.every(citation => (value.citations as Citation[]).some(shared =>
            shared.source_id === citation.source_id && shared.quote === citation.quote))))) {
      throw new Error('模型推荐缺少可核查的理由或引文')
    }
  }
  return value as unknown as AssistantReply
}

/** Suggested time is never substituted for the current source-derived item interval. */
export function proposalDiffers(suggestion: Suggestion, item: { start: string | null; end: string | null }) {
  return (suggestion.proposed_start_at !== null && (!item.start || Date.parse(suggestion.proposed_start_at) !== Date.parse(item.start))) ||
    (suggestion.proposed_end_at !== null && (!item.end || Date.parse(suggestion.proposed_end_at) !== Date.parse(item.end)))
}
