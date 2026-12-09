/** Pairwise prompt-version judge contracts and randomized comparison. */

import { randomInt } from 'node:crypto'

import type { Message } from '../types.js'
import { JudgeUnavailableError } from './judge.js'

export const PAIRWISE_REQUEST_SCHEMA_VERSION = 'gavio.pairwise-judge-request.v1'
export const PAIRWISE_RESPONSE_SCHEMA_VERSION = 'gavio.pairwise-judge-response.v1'
export const PAIRWISE_RESULT_SCHEMA_VERSION = 'gavio.pairwise-judge-result.v1'

export type PairwisePreference = 'first' | 'second' | 'tie'
export type PairwiseWinner = 'candidate' | 'baseline' | 'tie'
export type PairwiseOrder = 'first' | 'second'

export interface PairwiseJudgeConfigInit {
  type?: 'pairwise'
  criteria: string
}

export class PairwiseJudgeConfig {
  readonly type = 'pairwise' as const
  readonly criteria: string

  constructor(init: PairwiseJudgeConfigInit) {
    if (init.type !== undefined && init.type !== 'pairwise') {
      throw new Error('pairwise judge type must be pairwise')
    }
    if (typeof init.criteria !== 'string' || init.criteria.trim().length === 0) {
      throw new Error('pairwise judge criteria must be a non-empty string')
    }
    this.criteria = init.criteria
  }
}

export interface PairwiseJudgeRequestInit {
  caseId: string
  templateId: string
  messages: Message[]
  criteria: string
  firstResponse: string
  secondResponse: string
}

/** Transient randomized judge input; it contains response content and must not be logged. */
export class PairwiseJudgeRequest {
  readonly caseId: string
  readonly templateId: string
  readonly messages: Message[]
  readonly criteria: string
  readonly firstResponse: string
  readonly secondResponse: string

  constructor(init: PairwiseJudgeRequestInit) {
    this.caseId = init.caseId
    this.templateId = init.templateId
    this.messages = init.messages.map((message) => ({ ...message }))
    this.criteria = init.criteria
    this.firstResponse = init.firstResponse
    this.secondResponse = init.secondResponse
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: PAIRWISE_REQUEST_SCHEMA_VERSION,
      caseId: this.caseId,
      templateId: this.templateId,
      messages: this.messages,
      criteria: this.criteria,
      firstResponse: this.firstResponse,
      secondResponse: this.secondResponse,
    }
  }
}

export interface PairwiseJudgeResponseInit {
  schemaVersion: typeof PAIRWISE_RESPONSE_SCHEMA_VERSION
  preference: PairwisePreference
}

export class PairwiseJudgeResponse {
  readonly preference: PairwisePreference

  constructor(init: PairwiseJudgeResponseInit) {
    if (!['first', 'second', 'tie'].includes(init.preference)) {
      throw new Error('pairwise preference must be first, second, or tie')
    }
    this.preference = init.preference
  }

  static from(value: PairwiseJudgeResponse | PairwiseJudgeResponseInit): PairwiseJudgeResponse {
    if (value instanceof PairwiseJudgeResponse) return value
    if (value.schemaVersion !== PAIRWISE_RESPONSE_SCHEMA_VERSION) {
      throw new Error(`unsupported pairwise judge response schema: ${value.schemaVersion}`)
    }
    return new PairwiseJudgeResponse(value)
  }

  toJSON(): Record<string, unknown> {
    return { schemaVersion: PAIRWISE_RESPONSE_SCHEMA_VERSION, preference: this.preference }
  }
}

export interface PairwiseJudgeAdapter {
  readonly name: string
  judge(request: PairwiseJudgeRequest): Promise<PairwiseJudgeResponse | PairwiseJudgeResponseInit>
}

export interface PairwiseJudgeResult {
  schemaVersion: typeof PAIRWISE_RESULT_SCHEMA_VERSION
  candidateVersion: string
  baselineVersion: string
  winner: PairwiseWinner | null
  candidateOrder: PairwiseOrder
  passed: boolean
  availability: 'available' | 'unavailable'
  attempts: number
  adapter: string | null
  flags: string[]
}

export function resolvePairwiseWinner(
  preference: PairwisePreference,
  candidateOrder: PairwiseOrder,
): PairwiseWinner {
  if (preference === 'tie') return 'tie'
  return preference === candidateOrder ? 'candidate' : 'baseline'
}

export class PairwiseJudge {
  private readonly adapters: PairwiseJudgeAdapter[]

  constructor(
    adapters: PairwiseJudgeAdapter[] = [],
    private readonly randomOrder: () => boolean = () => randomInt(0, 2) === 1,
  ) {
    this.adapters = [...adapters]
    for (const adapter of this.adapters) {
      if (typeof adapter.name !== 'string' || adapter.name.trim().length === 0) {
        throw new Error('pairwise judge adapters require a non-empty name')
      }
    }
  }

  async evaluate(options: {
    caseId: string
    templateId: string
    messages: Message[]
    config: PairwiseJudgeConfig
    candidateResponse: string
    baselineResponse: string
    candidateVersion: string
    baselineVersion: string
  }): Promise<PairwiseJudgeResult> {
    const candidateOrder: PairwiseOrder = this.randomOrder() ? 'first' : 'second'
    const request = new PairwiseJudgeRequest({
      caseId: options.caseId,
      templateId: options.templateId,
      messages: options.messages,
      criteria: options.config.criteria,
      firstResponse: candidateOrder === 'first' ? options.candidateResponse : options.baselineResponse,
      secondResponse: candidateOrder === 'first' ? options.baselineResponse : options.candidateResponse,
    })
    let attempts = 0
    let hadUnavailable = false
    for (const adapter of this.adapters) {
      attempts += 1
      let rawResponse: PairwiseJudgeResponse | PairwiseJudgeResponseInit
      try {
        rawResponse = await adapter.judge(request)
      } catch (error) {
        if (error instanceof JudgeUnavailableError) {
          hadUnavailable = true
          continue
        }
        throw error
      }
      const response = PairwiseJudgeResponse.from(rawResponse)
      const winner = resolvePairwiseWinner(response.preference, candidateOrder)
      return {
        schemaVersion: PAIRWISE_RESULT_SCHEMA_VERSION,
        candidateVersion: options.candidateVersion,
        baselineVersion: options.baselineVersion,
        winner,
        candidateOrder,
        passed: winner === 'candidate' || winner === 'tie',
        availability: 'available',
        attempts,
        adapter: adapter.name,
        flags: hadUnavailable ? ['judge_unavailable'] : [],
      }
    }
    return {
      schemaVersion: PAIRWISE_RESULT_SCHEMA_VERSION,
      candidateVersion: options.candidateVersion,
      baselineVersion: options.baselineVersion,
      winner: null,
      candidateOrder,
      passed: false,
      availability: 'unavailable',
      attempts,
      adapter: null,
      flags: ['judge_unavailable'],
    }
  }
}
