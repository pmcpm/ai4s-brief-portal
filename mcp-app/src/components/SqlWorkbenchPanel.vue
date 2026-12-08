<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { callServerTool, copyText, downloadTextFile, hostState, showToast } from '@/lib/mcpBridge';
import { deleteSqlBookmark, saveSqlBookmark, workspaceStore } from '@/lib/store';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  initialSql?: string;
}>();

const WHITELIST_TABLES = [
  'dataip_sources',
  'dataip_records',
  'dataip_details',
  'dataip_source_details',
  'issues',
  'issue_highlights',
  'brief_items',
  'category_definitions',
];

const DEFAULT_SQL =
  "SELECT s.name AS province, COUNT(*) AS records\nFROM dataip_records r\nJOIN dataip_sources s ON r.source_id = s.id\nGROUP BY s.name\nORDER BY records DESC";

const sql = ref(props.initialSql || DEFAULT_SQL);
const limit = ref(100);
const loading = ref(false);
const error = ref('');
const result = ref<Record<string, any> | null>(props.initialPayload || null);
const colSearch = ref('');
const sortCol = ref('');
const sortAsc = ref(true);

const showSaveBox = ref(false);
const bookmarkName = ref('');
const bookmarkDesc = ref('');

watch(
  () => props.initialPayload,
  (v) => {
    if (v && Array.isArray(v.columns)) result.value = v;
  },
);

watch(
  () => props.initialSql,
  (s) => {
    if (s) sql.value = s;
  },
);

const filteredRows = computed<Record<string, any>[]>(() => {
  const rows: Record<string, any>[] = Array.isArray(result.value?.rows) ? result.value!.rows : [];
  const q = colSearch.value.trim().toLowerCase();
  let list = q ? rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q)) : [...rows];
  if (sortCol.value) {
    const k = sortCol.value;
    list.sort((a, b) => {
      const av = a[k];
      const bv = b[k];
      if (typeof av === 'number' && typeof bv === 'number') return sortAsc.value ? av - bv : bv - av;
      return sortAsc.value ? String(av ?? '').localeCompare(String(bv ?? '')) : String(bv ?? '').localeCompare(String(av ?? ''));
    });
  }
  return list;
});

function toggleSort(col: string): void {
  if (sortCol.value === col) sortAsc.value = !sortAsc.value;
  else {
    sortCol.value = col;
    sortAsc.value = false;
  }
}

async function runQuery(): Promise<void> {
  if (!hostState.canCallTools) return;
  loading.value = true;
  error.value = '';
  try {
    result.value = await callServerTool('run_readonly_sql', { sql: sql.value, limit: limit.value });
    sortCol.value = '';
  } catch (err: any) {
    error.value = String(err?.message || err || '查询失败');
  } finally {
    loading.value = false;
  }
}

async function onSaveBookmark(): Promise<void> {
  if (!bookmarkName.value.trim()) {
    showToast('请填写书签名称');
    return;
  }
  const ok = await saveSqlBookmark(bookmarkName.value.trim(), sql.value, bookmarkDesc.value.trim());
  if (ok) {
    bookmarkName.value = '';
    bookmarkDesc.value = '';
    showToast('SQL 书签已保存');
    showSaveBox.value = false;
  }
}

function insertTable(t: string): void {
  sql.value = `${sql.value.trimEnd()} ${t}`;
}

async function exportTable(fmt: 'csv' | 'markdown'): Promise<void> {
  const cols: string[] = result.value?.columns || [];
  const rows = filteredRows.value;
  if (!cols.length) return;
  if (fmt === 'csv') {
    const esc = (v: any) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [cols.map(esc).join(','), ...rows.map((r) => cols.map((c) => esc(r[c])).join(','))];
    const ok = downloadTextFile('readonly_sql_result.csv', lines.join('\n'), 'text/csv;charset=utf-8');
    if (!ok) await copyText(lines.join('\n'));
  } else {
    const lines = [
      `| ${cols.join(' | ')} |`,
      `| ${cols.map(() => '---').join(' | ')} |`,
      ...rows.map((r) => `| ${cols.map((c) => String(r[c] ?? '').replace(/\|/g, '\\|').replace(/\n/g, ' ')).join(' | ')} |`),
    ];
    await copyText(lines.join('\n'));
  }
}
</script>

<template>
  <div>
    <!-- Saved SQL Bookmarks -->
    <div v-if="workspaceStore.sqlBookmarks.length" class="card" style="padding: 9px 12px; margin-bottom: 10px">
      <div style="font-size: 11.5px; color: var(--fg-muted); margin-bottom: 6px">我的常用查询书签：</div>
      <div style="display: flex; flex-wrap: wrap; gap: 6px">
        <div
          v-for="bm in workspaceStore.sqlBookmarks"
          :key="bm.id"
          style="display: inline-flex; align-items: center; border: 1px solid var(--line-primary); border-radius: 999px; overflow: hidden; background: var(--bg-subtle)"
        >
          <button
            class="btn btn-sm btn-ghost"
            style="border: none; padding: 3px 9px"
            :title="bm.description || bm.sql_text"
            @click="sql = bm.sql_text"
          >
            {{ bm.name }}
          </button>
          <button
            class="btn btn-sm btn-ghost"
            style="border: none; padding: 3px 6px; color: var(--fg-muted)"
            title="删除书签"
            @click="deleteSqlBookmark(bm.id)"
          >
            ×
          </button>
        </div>
      </div>
    </div>

    <div class="card" style="margin-bottom: 10px">
      <div class="card-header" style="margin-bottom: 6px">
        <div>
          <h3 class="card-title">SQL 查询编辑器</h3>
          <p class="card-subtitle">支持单条 SELECT 查询，单次最多返回 200 行</p>
        </div>
        <div style="display: flex; gap: 6px; align-items: center">
          <select v-model.number="limit" class="select" style="min-width: 112px">
            <option :value="50">最多 50 行</option>
            <option :value="100">最多 100 行</option>
            <option :value="200">最多 200 行</option>
          </select>
          <button class="btn btn-sm" @click="showSaveBox = !showSaveBox">保存书签</button>
          <button class="btn btn-primary" :disabled="loading || !hostState.canCallTools" @click="runQuery">
            {{ loading ? '执行中…' : '▶ 运行查询' }}
          </button>
        </div>
      </div>

      <div style="display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 8px">
        <span style="font-size: 11px; color: var(--fg-muted); align-self: center">可用数据表：</span>
        <button
          v-for="t in WHITELIST_TABLES"
          :key="t"
          class="pill-btn mono"
          style="font-size: 11px; padding: 2px 7px"
          @click="insertTable(t)"
        >
          {{ t }}
        </button>
      </div>

      <textarea
        v-model="sql"
        class="textarea mono"
        rows="4"
        style="width: 100%; resize: vertical; line-height: 1.5; font-size: 12px"
        placeholder="输入 SELECT 查询语句…"
      />

      <div v-if="showSaveBox" class="toolbar" style="margin-top: 8px; margin-bottom: 0">
        <input v-model="bookmarkName" class="input" style="width: 180px" placeholder="书签名称（如：按月统计）" />
        <input v-model="bookmarkDesc" class="input" style="flex: 1" placeholder="备注说明（可选）" />
        <button class="btn btn-primary btn-sm" @click="onSaveBookmark">确认保存</button>
      </div>

      <div v-if="error" class="caveat-box" style="border-left-color: var(--danger); color: var(--danger)">{{ error }}</div>
    </div>

    <div v-if="result" class="card">
      <div class="card-header">
        <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
          <h3 class="card-title">查询结果</h3>
          <span class="badge badge-accent num">{{ result.row_count }} 行</span>
          <span v-if="result.truncated" class="badge badge-warn">已展示前 {{ result.limit_applied }} 行</span>
        </div>
        <div style="display: flex; gap: 6px; align-items: center">
          <input v-model="colSearch" class="input" style="width: 160px" placeholder="在结果中过滤…" />
          <button class="btn btn-sm" @click="exportTable('csv')">导出 CSV</button>
          <button class="btn btn-sm" @click="exportTable('markdown')">复制 MD</button>
        </div>
      </div>

      <div class="table-wrap" style="max-height: 420px; overflow-y: auto">
        <table class="data-table">
          <thead>
            <tr>
              <th v-for="col in result.columns || []" :key="col" style="cursor: pointer" @click="toggleSort(col)">
                {{ col }}
                <span v-if="sortCol === col">{{ sortAsc ? ' ↑' : ' ↓' }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(r, idx) in filteredRows" :key="idx">
              <td v-for="col in result.columns || []" :key="col" class="num" style="max-width: 300px; word-break: break-word">
                {{ r[col] ?? '' }}
              </td>
            </tr>
            <tr v-if="!filteredRows.length">
              <td :colspan="(result.columns || []).length || 1" class="empty-state">无结果行</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
