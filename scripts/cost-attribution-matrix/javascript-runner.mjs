import { readFileSync } from 'node:fs'
import { jsonlRuntimeExporter } from '../../packages/gavio-js/dist/esm/exporters/index.js'
import { buildCostAttributionReport } from '../../packages/gavio-js/dist/esm/inspector/cost-attribution.js'

function readEventsJsonl(path) {
  return readFileSync(path, 'utf8')
    .split(/\r?\n/)
    .filter((line) => line.trim().length > 0)
    .map((line) => JSON.parse(line))
}

function main(argv) {
  const [mode, inputPath, outputOrGroup, extra] = argv
  if (mode === 'produce') {
    const events = JSON.parse(readFileSync(inputPath, 'utf8'))
    const exporter = jsonlRuntimeExporter({ path: outputOrGroup })
    for (const event of events) exporter.exportEvent(event)
    return 0
  }
  if (mode === 'consume') {
    const report = buildCostAttributionReport(readEventsJsonl(inputPath), outputOrGroup)
    process.stdout.write(`${JSON.stringify(report)}\n`)
    return 0
  }
  if (mode === 'reject') {
    buildCostAttributionReport(readEventsJsonl(inputPath), outputOrGroup)
    process.stderr.write('unsupported groupBy was accepted\n')
    return 3
  }
  if (extra === undefined) process.stderr.write('invalid runner arguments\n')
  else process.stderr.write('unexpected runner arguments\n')
  return 2
}

try {
  process.exitCode = main(process.argv.slice(2))
} catch (error) {
  const message = error instanceof Error ? error.message : String(error)
  process.stderr.write(`cost attribution runner failed: ${message}\n`)
  process.exitCode = 2
}
