import { execSync } from 'node:child_process';
import { statSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const outDir = resolve(root, '../backend/mcp/ui_dist');

for (const bundle of ['lite', 'workbench']) {
  console.log(`\n[mcp-app] Building ${bundle}.html ...`);
  execSync('npx vite build', {
    cwd: root,
    stdio: 'inherit',
    env: { ...process.env, MCP_BUNDLE: bundle },
  });
  const sizeKb = (statSync(resolve(outDir, `${bundle}.html`)).size / 1024).toFixed(1);
  console.log(`[mcp-app] Built ${bundle}.html -> ${sizeKb} KB`);
}
