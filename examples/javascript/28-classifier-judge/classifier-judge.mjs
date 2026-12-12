import {
  ClassifierJudge,
  ClassifierJudgeResponse,
  EvalSuite,
  JudgeUnavailableError,
  PromptRegistry,
  PromptTemplate,
} from 'gavio/prompts'

const registry = new PromptRegistry([
  new PromptTemplate({
    id: 'support.reply',
    version: '1.0.0',
    messages: [
      { role: 'system', content: 'You are a concise support assistant.' },
      { role: 'user', content: 'Explain the refund outcome for {{ customer }}.' },
    ],
    requiredVariables: ['customer'],
  }),
])

const suite = new EvalSuite({
  id: 'support-semantic',
  cases: [{
    id: 'refund-explained',
    templateId: 'support.reply',
    variables: { customer: 'Avery' },
    assertions: [],
    judge: {
      type: 'classifier',
      criteria: 'The answer accurately explains whether the refund was approved.',
      confidenceThreshold: 0.8,
      onLowConfidence: 'escalate',
      onUnavailable: 'pass_with_flag',
      onEscalationExhausted: 'fail',
    },
  }],
})

const primary = {
  name: 'primary',
  async judge() {
    throw new JudgeUnavailableError('primary judge is offline')
  },
}
const fallback = {
  name: 'local-fallback',
  async judge() {
    return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.93 })
  },
}

const report = await suite.run(
  registry,
  () => 'Your refund was approved.',
  { judge: new ClassifierJudge([primary, fallback]) },
)
const serialized = JSON.stringify(report)
console.log(JSON.stringify({
  passed: report.cases[0].passed,
  judge: report.cases[0].judge,
  rawResponseStored: serialized.includes('Your refund was approved.'),
}, null, 2))
