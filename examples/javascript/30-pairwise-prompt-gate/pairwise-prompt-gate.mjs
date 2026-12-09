import {
  EvalSuite,
  PairwiseJudge,
  PairwiseJudgeResponse,
  PromptRegistry,
  PromptTemplate,
  evaluatePromptVersionGate,
} from 'gavio/prompts'

const registry = new PromptRegistry([
  new PromptTemplate({
    id: 'support.reply',
    version: '1.0.0',
    messages: [{ role: 'user', content: 'Reset password for {{ customer }}.' }],
    requiredVariables: ['customer'],
  }),
  new PromptTemplate({
    id: 'support.reply',
    version: '2.0.0',
    messages: [{ role: 'user', content: 'Reset password for {{ customer }}.' }],
    requiredVariables: ['customer'],
  }),
])

const suite = new EvalSuite({
  id: 'support-pairwise',
  cases: [{
    id: 'password-reset',
    templateId: 'support.reply',
    templateVersion: '2.0.0',
    variables: { customer: 'Avery' },
    assertions: [],
    judge: {
      type: 'pairwise',
      criteria: 'Prefer the more correct and helpful answer.',
    },
  }],
})

const localJudge = {
  name: 'local-pairwise',
  async judge(request) {
    const preference = request.firstResponse.length > request.secondResponse.length ? 'first' : 'second'
    return new PairwiseJudgeResponse({
      schemaVersion: 'gavio.pairwise-judge-response.v1',
      preference,
    })
  },
}

const report = await suite.run(
  registry,
  (prompt) => prompt.lineage.templateVersion === '2.0.0'
    ? 'Open account settings, choose Security, and select Reset password. Follow the link sent to your email.'
    : 'Use the reset link.',
  { pairwiseJudge: new PairwiseJudge([localJudge]) },
)
const gate = evaluatePromptVersionGate(report, {
  promptId: 'support.reply',
  promptVersion: '2.0.0',
  suiteId: 'support-pairwise',
})
const serialized = JSON.stringify(report)
console.log(JSON.stringify({
  gatePassed: gate.passed,
  pairwise: report.cases[0].pairwiseJudge,
  rawResponsesStored: serialized.includes('Use the reset link.'),
}, null, 2))
