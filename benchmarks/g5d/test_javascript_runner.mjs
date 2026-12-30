import assert from 'node:assert/strict'
import test from 'node:test'

import { expectedAaOrder, expectedPairOrder } from './javascript_process_runner.mjs'

test('JavaScript G5d baseline/candidate order is deterministic and balanced', () => {
  const first = Array.from({ length: 10 }, (_, index) => expectedPairOrder(271828, 'javascript', 'candidate-metadata-only', index + 1, 10))
  const repeated = Array.from({ length: 10 }, (_, index) => expectedPairOrder(271828, 'javascript', 'candidate-metadata-only', index + 1, 10))
  assert.deepEqual(first, repeated)
  assert.equal(first.filter((value) => value === 'baseline-first').length, 5)
  assert.equal(first.filter((value) => value === 'candidate-first').length, 5)
})

test('JavaScript G5d A/A order is deterministic and balanced', () => {
  const first = Array.from({ length: 10 }, (_, index) => expectedAaOrder(271828, 'javascript', index + 1, 10))
  const repeated = Array.from({ length: 10 }, (_, index) => expectedAaOrder(271828, 'javascript', index + 1, 10))
  assert.deepEqual(first, repeated)
  assert.equal(first.filter((value) => value === 'left-first').length, 5)
  assert.equal(first.filter((value) => value === 'right-first').length, 5)
})
