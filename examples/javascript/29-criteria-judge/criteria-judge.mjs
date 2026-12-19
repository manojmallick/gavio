import {
  CriteriaJudge,
  CriteriaJudgeResponse,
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
  id: 'support-criteria',
  cases: [{
    id: 'refund-explained',
    templateId: 'support.reply',
    variables: { customer: 'Avery' },
    assertions: [],
    judge: {
      type: 'criteria',
      criteria: [
        { id: 'refund-policy', text: 'Explain the refund policy.' },
        { id: 'next-step', text: 'Give a next step.' },
      ],
    },
  }],
})

const primary = {
  name: 'primary',
  async judge() { throw new JudgeUnavailableError('primary judge is offline') },
}
const fallback = {
  name: 'local-fallback',
  async judge() {
    return new CriteriaJudgeResponse({
      schemaVersion: 'gavio.criteria-judge-response.v1',
      results: [
        { criterionId: 'refund-policy', verdict: 'pass', reason: 'Explains the outcome.' },
        { criterionId: 'next-step', verdict: 'fail', reason: 'No next step is offered.' },
      ],
    })
  },
}

const report = await suite.run(
  registry,
  () => 'Your refund was approved.',
  { criteriaJudge: new CriteriaJudge([primary, fallback]) },
)
const serialized = JSON.stringify(report)
console.log(JSON.stringify({
  passed: report.cases[0].passed,
  criteria: report.cases[0].criteriaJudge,
  rawResponseStored: serialized.includes('Your refund was approved.'),
}, null, 2))
