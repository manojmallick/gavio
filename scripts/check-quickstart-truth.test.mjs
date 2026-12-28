// Run with: node --test scripts/check-quickstart-truth.test.mjs
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import { checkQuickstartTruth } from './check-quickstart-truth.mjs'

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

function fixture() {
  const root = mkdtempSync(join(tmpdir(), 'gavio-quickstart-truth-'))
  const files = {
    'examples/python/01-quickstart/quickstart.py': [
      'import asyncio',
      'from gavio import Gateway',
      'from gavio.interceptors.pii import PiiGuard',
      '',
      'async def main():',
      '    gw = Gateway.builder().dev_mode(True).use(PiiGuard()).build()',
      '    await gw.complete(messages=[])',
      '',
      'asyncio.run(main())',
      '',
    ].join('\n'),
    'examples/javascript/01-quickstart/quickstart.mjs': [
      "import { Gateway } from 'gavio'",
      "import { piiGuard } from 'gavio/interceptors/pii'",
      'const gw = new Gateway({ devMode: true }).use(piiGuard())',
      'await gw.complete({ messages: [] })',
      '',
    ].join('\n'),
    'examples/javascript/01-quickstart/package.json': '{"type":"module"}\n',
    'examples/java/01-quickstart/src/main/java/Quickstart.java': [
      'public class Quickstart {',
      '  public static void main(String[] args) {',
      '    Gateway.builder().devMode(true).use(new PiiGuard());',
      '  }',
      '}',
      '',
    ].join('\n'),
  }
  for (const [path, content] of Object.entries(files)) {
    const full = join(root, path)
    mkdirSync(dirname(full), { recursive: true })
    writeFileSync(full, content)
  }
  const blocks = {
    python: files['examples/python/01-quickstart/quickstart.py'].trimEnd(),
    javascript: files['examples/javascript/01-quickstart/quickstart.mjs'].trimEnd(),
    java: files['examples/java/01-quickstart/src/main/java/Quickstart.java'].trimEnd(),
  }
  const page = (heading, languages) => [
    heading,
    ...languages.flatMap((language) => [`\`\`\`${language}`, blocks[language], '\`\`\`']),
    '',
  ].join('\n')
  writeFileSync(join(root, 'README.md'), page('## Quick start (dev mode — no API key, no network)', ['python', 'javascript', 'java']))
  for (const path of ['docs/getting-started.md', 'docs-vp/guide/getting-started.md']) {
    const full = join(root, path)
    mkdirSync(dirname(full), { recursive: true })
    writeFileSync(full, page('## Hello, gateway (dev mode)', ['python', 'javascript', 'java']))
  }
  mkdirSync(join(root, 'docs-vp'), { recursive: true })
  writeFileSync(join(root, 'docs-vp/index.md'), page('## 30-second taste (Python, dev mode — no key)', ['python']))
  return root
}

test('checked-in quickstart pages match the three tested examples', () => {
  assert.deepEqual(checkQuickstartTruth(repoRoot).errors, [])
})

test('a documentation copy cannot drop the ordinary Python script wrapper', () => {
  const root = fixture()
  const readme = join(root, 'README.md')
  const content = readFileSync(readme, 'utf8')
  writeFileSync(readme, content.replace('asyncio.run(main())\n', ''))
  assert.ok(checkQuickstartTruth(root).errors.some((error) => error.includes('README.md: python quickstart differs')))
})

test('the canonical examples must keep their mock privacy configuration', () => {
  const root = fixture()
  const python = join(root, 'examples/python/01-quickstart/quickstart.py')
  const content = readFileSync(python, 'utf8')
  writeFileSync(python, content.replace('.dev_mode(True)', '.dev_mode(False)'))
  assert.ok(checkQuickstartTruth(root).errors.some((error) => error.includes('quickstart must include dev mode')))
})
