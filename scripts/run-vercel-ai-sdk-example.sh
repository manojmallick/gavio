#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

npm ci --no-audit --no-fund --prefix "$ROOT/packages/gavio-js"
npm run build --prefix "$ROOT/packages/gavio-js"
npm ci --no-audit --no-fund --prefix "$ROOT/examples/integrations/vercel-ai-sdk"
npm start --silent --prefix "$ROOT/examples/integrations/vercel-ai-sdk"
