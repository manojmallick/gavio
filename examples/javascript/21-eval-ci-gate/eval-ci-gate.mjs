import { fileURLToPath } from 'node:url'
import { runEvalFile } from 'gavio/prompts/runner'

const suitePath = fileURLToPath(new URL('./suite.json', import.meta.url))
const baselinePath = fileURLToPath(new URL('./baseline-report.json', import.meta.url))
const result = await runEvalFile(suitePath, {
  baselinePath,
  failUnder: 0.9,
  maxRegression: 0,
})
const report = JSON.stringify(result.toJSON())
if (report.includes('temporary passwords.') || report.includes('payment details are needed')) {
  throw new Error('raw candidate output was included in the eval report')
}
if (!result.passed) throw new Error(`release gate failed: ${result.gate.reasons.join(', ')}`)

console.log(`score=${result.report.score} baseline=${result.gate.baselineScore} delta=${result.gate.scoreDelta}`)
console.log(`passed=${result.passed} workflow=${result.workflow?.passed ?? 'not linked'} raw_output_stored=false`)
