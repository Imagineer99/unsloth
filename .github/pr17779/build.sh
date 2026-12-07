set -eu
harness=$(cd "$(dirname "$0")" && pwd)
test "$(git -C "$1" rev-parse HEAD)" = "$2"
cd "$1/studio/frontend"
cp "$harness"/probe.{tsx,html,config.ts} .
npm ci --ignore-scripts --no-fund --no-audit
node_modules/.bin/vite build --config probe.config.ts
printf '%s\n' "$2" > probe-dist/revision.txt
