#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

mvn -B -f "$repo_root/packages/gavio-java/pom.xml" \
  -pl gavio-spring-ai -am install -Dmaven.test.skip=true
output="$(mvn -B -f "$repo_root/examples/integrations/spring-ai/pom.xml" test exec:java 2>&1)"
printf '%s\n' "$output"
grep -Fq 'mockDelegate.emailForwarded=false' <<<"$output"
grep -Fq 'auditPiiTypes=[EMAIL]' <<<"$output"
grep -Fq 'outcome=allow' <<<"$output"
