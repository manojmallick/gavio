import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  buildDoraProviderRegister,
  buildDoraProviderRegisterExport,
  doraProviderRegisterDigest,
  doraProviderRegisterExportDigest,
  verifyDoraProviderRegister,
  verifyDoraProviderRegisterExport,
} from '../../src/interceptors/pii/index.js'

const registerUrl = new URL('../../../../test-vectors/compliance/provider-register.json', import.meta.url)
const eventsUrl = new URL('../../../../test-vectors/compliance/provider-call-events.jsonl', import.meta.url)
const exportUrl = new URL('../../../../test-vectors/compliance/provider-register-export.json', import.meta.url)
const register = JSON.parse(readFileSync(fileURLToPath(registerUrl), 'utf8')) as Record<string, any>
const events = readFileSync(fileURLToPath(eventsUrl), 'utf8').trim().split('\n').map((line) => JSON.parse(line) as Record<string, any>)
const vector = JSON.parse(readFileSync(fileURLToPath(exportUrl), 'utf8')) as Record<string, any>

describe('DORA provider register', () => {
  it('verifies and rebuilds the shared cross-SDK B_05.01 vector', () => {
    expect(verifyDoraProviderRegister(register)).toBe(true)
    expect(doraProviderRegisterDigest(register)).toBe(register.integrity.value)
    expect(verifyDoraProviderRegisterExport(vector)).toBe(true)
    expect(doraProviderRegisterExportDigest(vector)).toBe(vector.integrity.value)
    const result = buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events,
    })
    expect(result).toEqual(vector)
    expect(result.providers.map((provider) => provider.providerKey)).toEqual(['orionai', 'northstarcloud'])
    expect(JSON.stringify(result)).not.toContain('unusedlabs')
    expect(result.routeEvidence.map((route) => route.attempt)).toEqual([1, 2, 1])
    expect(result.routeEvidence[1]).toMatchObject({
      eventId: 'event-call-002',
      model: 'northstar-final-model',
      providerKey: 'northstarcloud',
    })
    expect(JSON.stringify(result)).not.toContain('private prompt content')
  })

  it('rejects tampering and malformed source or runtime events', () => {
    const changedRegister = structuredClone(register)
    changedRegister.providers[0].annualExpense += 1
    expect(verifyDoraProviderRegister(changedRegister)).toBe(false)
    expect(() => buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: changedRegister as any,
      events,
    })).toThrow(/failed verification/)

    const changedExport = structuredClone(vector)
    changedExport.doraRows[0]['B_05.01.0010'] = 'tampered'
    expect(verifyDoraProviderRegisterExport(changedExport)).toBe(false)
    const wrongDigest = structuredClone(vector)
    wrongDigest.integrity.value = '0'.repeat(64)
    expect(verifyDoraProviderRegisterExport(wrongDigest)).toBe(false)

    const unknownProvider = structuredClone(events[1]!)
    unknownProvider.data.provider = 'unknown'
    expect(() => buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events: [unknownProvider],
    })).toThrow(/unknown provider key/)

    const malformedEvent = structuredClone(events[1]!)
    delete malformedEvent.data.attempt
    expect(() => buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events: [malformedEvent],
    })).toThrow(/is malformed/)

    const unsupportedEventType = structuredClone(events[0]!)
    unsupportedEventType.type = 'unknown.event'
    expect(() => buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events: [unsupportedEventType],
    })).toThrow(/unsupported Inspector event type/)
  })

  it('rejects duplicate provider identities and attempts', () => {
    const duplicateIdentity = structuredClone(register.providers[0])
    duplicateIdentity.providerKey = 'other-provider'
    expect(() => buildDoraProviderRegister([register.providers[0], duplicateIdentity])).toThrow(/duplicate provider identity/)

    const duplicateAttempt = structuredClone(events[1]!)
    duplicateAttempt.eventId = 'event-call-extra'
    expect(() => buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events: [events[1]!, duplicateAttempt],
    })).toThrow(/duplicate provider call attempt/)

    expect(() => buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events: [events[1]!, structuredClone(events[1]!)],
    })).toThrow(/duplicate runtime event ID/)
  })

  it('accepts a quiet runtime export as an empty observed provider set', () => {
    const result = buildDoraProviderRegisterExport({
      generatedAt: vector.generatedAt,
      providerRegister: register as any,
      events: [],
    })
    expect(result.providers).toEqual([])
    expect(result.doraRows).toEqual([])
    expect(result.routeEvidence).toEqual([])
    expect(verifyDoraProviderRegisterExport(result)).toBe(true)
  })
})
