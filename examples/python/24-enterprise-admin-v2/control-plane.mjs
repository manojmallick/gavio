import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { startControlPlane } from '../../../apps/control-plane/src/server.mjs'

const started = await startControlPlane({
  port: 0,
  demoEnabled: true,
  statePath: join(mkdtempSync(join(tmpdir(), 'gavio-admin-v2-')), 'state.json'),
})

try {
  const adminKey = await post(started.url, '/api/admin-keys', {
    id: 'admin-v2-demo',
    name: 'Local demo seeder',
    scopes: ['admin:write'],
  })
  const seeded = await post(started.url, '/api/demo/seed', {}, {
    authorization: `Bearer ${adminKey.token}`,
  })
  console.log(JSON.stringify({
    url: started.url,
    runtimeKey: seeded.runtimeToken,
    policySource: seeded.policySource,
  }))
} catch (error) {
  await new Promise((resolve) => started.server.close(resolve))
  throw error
}

process.on('SIGTERM', () => {
  started.server.close(() => process.exit(0))
})

async function post(base, path, body, headers = {}) {
  const response = await fetch(`${base}${path}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', ...headers },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(`${path}: ${await response.text()}`)
  return response.json()
}
