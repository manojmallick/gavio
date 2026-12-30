/** jsonlSink — append-only JSON-lines audit store (F-DX-08, F-QUA-09). */

import {
  closeSync,
  existsSync,
  fsyncSync,
  mkdirSync,
  openSync,
  readFileSync,
  renameSync,
  writeFileSync,
} from 'node:fs'
import { dirname } from 'node:path'
import type { AuditRecord } from '../record.js'
import type { AuditSink } from '../sink.js'

export interface JsonlSinkOptions {
  path: string
  /** Sync each appended record before write resolves. Defaults to false. */
  fsync?: boolean
}

/**
 * Append each audit record as one JSON line. Optional `fsync` waits for the
 * platform file-sync call before the write resolves.
 *
 * Supports `purge(subjectId)` for right-to-erasure: matching lines are dropped
 * and the file is rewritten atomically (temp file + rename).
 */
export function jsonlSink(options: JsonlSinkOptions): AuditSink {
  const { path, fsync = false } = options
  mkdirSync(dirname(path), { recursive: true })
  return {
    async write(record: AuditRecord): Promise<void> {
      const fd = openSync(path, 'a')
      try {
        writeFileSync(fd, JSON.stringify(record.toJSON()) + '\n', 'utf8')
        if (fsync) fsyncSync(fd)
      } finally {
        closeSync(fd)
      }
    },
    async purge(subjectId: string): Promise<number> {
      if (!existsSync(path)) return 0
      const kept: string[] = []
      let removed = 0
      for (const line of readFileSync(path, 'utf8').split('\n')) {
        if (line.trim() === '') continue
        try {
          if ((JSON.parse(line) as { subjectId?: unknown }).subjectId === subjectId) {
            removed++
            continue
          }
        } catch {
          // preserve non-JSON lines untouched
        }
        kept.push(line)
      }
      if (removed > 0) {
        const tmp = path + '.tmp'
        writeFileSync(tmp, kept.map((l) => l + '\n').join(''), 'utf8')
        renameSync(tmp, path)
      }
      return removed
    },
  }
}
