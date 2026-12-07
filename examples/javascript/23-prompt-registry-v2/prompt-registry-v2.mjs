import { PromptRegistry } from 'gavio/prompts'

const secret = 'registry-v2-test-secret'
const registry = PromptRegistry.fromFile(new URL('./prompts.json', import.meta.url), {
  verifySecret: secret,
})
const selected = registry.get('support.reply', '^1.0.0')
const rendered = registry.render('support.reply', {
  customerName: 'Avery',
  topic: 'refund status',
  orderId: 'A-100',
}, '^1.0.0')
const diff = registry.diff('support.reply', '1.0.0', '1.1.0')

console.log(`selected=${selected.id}@${selected.version} approval=${selected.approval?.status ?? 'unreviewed'}`)
console.log(rendered.messages.at(-1)?.content)
console.log(`metadata_safe_changes=${diff.changes.length}`)
