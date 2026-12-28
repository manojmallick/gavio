#!/usr/bin/env node
// Keep the first Python, JavaScript, and Java quickstarts in sync with their
// tested example sources. Usage: node scripts/check-quickstart-truth.mjs

import { readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const defaultRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

const sourcePaths = {
  python: 'examples/python/01-quickstart/quickstart.py',
  javascript: 'examples/javascript/01-quickstart/quickstart.mjs',
  java: 'examples/java/01-quickstart/src/main/java/Quickstart.java',
}

const pages = [
  {
    file: 'README.md',
    heading: '## Quick start (dev mode — no API key, no network)',
    languages: ['python', 'javascript', 'java'],
  },
  {
    file: 'docs/getting-started.md',
    heading: '## Hello, gateway (dev mode)',
    languages: ['python', 'javascript', 'java'],
  },
  {
    file: 'docs-vp/guide/getting-started.md',
    heading: '## Hello, gateway (dev mode)',
    languages: ['python', 'javascript', 'java'],
  },
  {
    file: 'docs-vp/index.md',
    heading: '## 30-second taste (Python, dev mode — no key)',
    languages: ['python'],
  },
]

function normalized(text) {
  return text.replaceAll('\r\n', '\n').trim()
}

function sectionAfter(text, heading, file, errors) {
  const start = text.indexOf(heading)
  if (start < 0) {
    errors.push(`${file}: missing quickstart section ${JSON.stringify(heading)}`)
    return ''
  }
  const bodyStart = start + heading.length
  const nextHeading = text.slice(bodyStart).search(/^## /m)
  return nextHeading < 0 ? text.slice(bodyStart) : text.slice(bodyStart, bodyStart + nextHeading)
}

function fencedBlock(section, languages) {
  const pattern = /```([\w+-]+)\r?\n([\s\S]*?)\r?\n```/g
  for (const match of section.matchAll(pattern)) {
    if (languages.includes(match[1])) return match[2]
  }
  return null
}

function validateSource(root, language, source, errors) {
  const requirements = {
    python: [
      ['asyncio.run(main())', /asyncio\.run\(main\(\)\)/],
      ['an async main function', /async\s+def\s+main\s*\(/],
      ['dev mode', /\.dev_mode\(True\)/],
      ['PiiGuard', /PiiGuard/],
    ],
    javascript: [
      ['an ESM package', /"type"\s*:\s*"module"/],
      ['dev mode', /new\s+Gateway\(\{\s*devMode:\s*true\s*\}\)/],
      ['PiiGuard', /\.use\(piiGuard\(\)\)/],
      ['an awaited gateway call', /await\s+gw\.complete\(/],
    ],
    java: [
      ['a main method', /public\s+static\s+void\s+main\s*\(/],
      ['dev mode', /\.devMode\(true\)/],
      ['PiiGuard', /new\s+PiiGuard\s*\(/],
    ],
  }
  const combined = language === 'javascript'
    ? `${source}\n${readFileSync(join(root, 'examples/javascript/01-quickstart/package.json'), 'utf8')}`
    : source
  for (const [label, pattern] of requirements[language]) {
    if (!pattern.test(combined)) errors.push(`${sourcePaths[language]}: quickstart must include ${label}`)
  }
}

export function checkQuickstartTruth(root = defaultRoot) {
  const errors = []
  const sources = {}
  for (const [language, path] of Object.entries(sourcePaths)) {
    try {
      sources[language] = normalized(readFileSync(join(root, path), 'utf8'))
      validateSource(root, language, sources[language], errors)
    } catch (error) {
      errors.push(`${path}: cannot read source (${error.message})`)
    }
  }

  for (const page of pages) {
    let text
    try {
      text = readFileSync(join(root, page.file), 'utf8')
    } catch (error) {
      errors.push(`${page.file}: cannot read page (${error.message})`)
      continue
    }
    const section = sectionAfter(text, page.heading, page.file, errors)
    for (const language of page.languages) {
      const aliases = language === 'javascript' ? ['javascript', 'typescript'] : [language]
      const block = fencedBlock(section, aliases)
      if (block === null) {
        errors.push(`${page.file}: missing ${language} quickstart code block`)
      } else if (sources[language] !== undefined && normalized(block) !== sources[language]) {
        errors.push(`${page.file}: ${language} quickstart differs from ${sourcePaths[language]}`)
      }
    }
  }

  return { errors }
}

function main() {
  const { errors } = checkQuickstartTruth(defaultRoot)
  if (errors.length > 0) {
    console.error(`${errors.length} quickstart documentation issue(s):`)
    for (const error of errors) console.error(`  - ${error}`)
    process.exit(1)
  }
  console.log('quickstart docs match the tested three-SDK examples.')
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main()
}
