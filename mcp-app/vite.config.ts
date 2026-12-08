import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { viteSingleFile } from 'vite-plugin-singlefile';

const bundle = process.env.MCP_BUNDLE === 'lite' ? 'lite' : 'workbench';
const inputFile = resolve(__dirname, `${bundle}.html`);
const outDir = resolve(__dirname, '../backend/mcp/ui_dist');

export default defineConfig({
  plugins: [vue(), viteSingleFile({ removeViteModuleLoader: true })],
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  build: {
    outDir,
    emptyOutDir: false,
    target: 'es2020',
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    minify: 'esbuild',
    rollupOptions: {
      input: inputFile,
      output: {
        inlineDynamicImports: true,
      },
    },
  },
});
