import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const bundle = process.argv[2] === 'lite' ? 'lite' : 'workbench';
const root = fileURLToPath(new URL('..', import.meta.url));
const child = spawn('npx', ['vite', '--port', '5188', '--open', `/${bundle}.html`], {
  cwd: root,
  stdio: 'inherit',
  shell: true,
  env: { ...process.env, MCP_BUNDLE: bundle },
});
child.on('exit', (code) => process.exit(code ?? 0));
