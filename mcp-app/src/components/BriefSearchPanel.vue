<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import type { BriefIssueItem, BriefItemRecord } from '@/lib/types';
import { callServerTool, copyText, downloadTextFile, hostState, openExternalUrl, showToast } from '@/lib/mcpBridge';
import { isBookmarked, toggleBookmark } from '@/lib/store';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  issues?: BriefIssueItem[];
  categories?: { key: string; name: string }[];
  initialFilters?: {
    issue_number?: number | null;
    category?: string;
    keyword?: string;
    institution?: string;
  };
}>();

const filters = reactive({
  issue_number: props.initialFilters?.issue_number ? String(props.initialFilters.issue_number) : '',
  category: props.initialFilters?.category || '',
  keyword: props.initialFilters?.keyword || '',
  institution: props.initialFilters?.institution || '',
  limit: 20,
  offset: 0,
});

const loading = ref(false);
const exporting = ref(false);
const data = ref<Record<string, any> | null>(props.initialPayload || null);
const expandedIds = ref<Set<number>>(new Set());

const items = computed<BriefItemRecord[]>(() => data.value?.items || []);
const total = computed(() => Number(data.value?.total ?? items.value.length));
const page = computed(() => Math.floor(filters.offset / filters.limit) + 1);
const pages = computed(() => Math.max(1, Math.ceil(total.value / filters.limit)));

async function runSearch(resetOffset = true): Promise<void> {
  if (resetOffset) filters.offset = 0;
  if (!hostState.canCallTools) return;
  loading.value = true;
  try {
    const args: Record<string, any> = { limit: filters.limit, offset: filters.offset };
    if (filters.issue_number) args.issue_number = Number(filters.issue_number);
    if (filters.category) args.category = filters.category;
    if (filters.keyword.trim()) args.keyword = filters.keyword.trim();
    if (filters.institution.trim()) args.institution = filters.institution.trim();
    data.value = await callServerTool('search_brief_items', args);
  } finally {
    loading.value = false;
  }
}

watch(
  () => props.initialPayload,
  (v) => {
    if (v) data.value = v;
  },
);

onMounted(() => {
  if (!data.value && hostState.canCallTools) {
    runSearch(true);
  }
});

watch(
  () => props.initialFilters,
  (nf) => {
    if (!nf) return;
    filters.issue_number = nf.issue_number ? String(nf.issue_number) : '';
    filters.category = nf.category || '';
    filters.keyword = nf.keyword || '';
    filters.institution = nf.institution || '';
    runSearch(true);
  },
  { deep: true },
);

function toggleExpand(id: number): void {
  const s = new Set(expandedIds.value);
  if (s.has(id)) s.delete(id);
  else s.add(id);
  expandedIds.value = s;
}

async function onBookmark(it: BriefItemRecord): Promise<void> {
  await toggleBookmark({
    item_type: 'brief',
    ref_id: it.id,
    title: it.title,
    subtitle: `第${it.issue_number}期 / ${it.category}${it.normalized_source || it.source_name ? ' / ' + (it.normalized_source || it.source_name) : ''}`,
    meta: {
      issue_number: it.issue_number,
      category: it.category,
      normalized_source: it.normalized_source || it.source_name,
      source_channel: it.source_channel,
      source_url: it.source_url,
      content_preview: (it.content || '').slice(0, 260),
    },
  });
}

async function exportBriefs(fmt: 'csv' | 'markdown'): Promise<void> {
  if (!hostState.canCallTools) return;
  exporting.value = true;
  try {
    const args: Record<string, any> = { kind: 'brief_search', format: fmt, max_rows: 500 };
    if (filters.issue_number) args.issue_number = Number(filters.issue_number);
    if (filters.category) args.category = filters.category;
    if (filters.keyword.trim()) args.keyword = filters.keyword.trim();
    if (filters.institution.trim()) args.institution = filters.institution.trim();
    const res = await callServerTool<{ filename: string; content_text: string; row_count: number }>('app_export_data', args);
    if (fmt === 'csv') {
      const ok = downloadTextFile(res.filename, res.content_text, 'text/csv;charset=utf-8');
      if (!ok) await copyText(res.content_text);
    } else {
      await copyText(res.content_text);
      showToast(`已复制 ${res.row_count} 条快报 Markdown`);
    }
  } catch (err: any) {
    showToast(`导出失败：${err?.message || err}`);
  } finally {
    exporting.value = false;
  }
}

defineExpose({ runSearch });
</script>

<template>
  <div>
    <div class="toolbar">
      <select v-if="issues?.length" v-model="filters.issue_number" class="select" @change="runSearch(true)">
        <option value="">全部期次</option>
        <option v-for="iss in issues" :key="iss.id" :value="String(iss.number)">第 {{ iss.number }} 期 ({{ iss.item_count }})</option>
      </select>
      <select v-if="categories?.length" v-model="filters.category" class="select" @change="runSearch(true)">
        <option value="">全部分类</option>
        <option v-for="c in categories" :key="c.key" :value="c.name">{{ c.name }}</option>
      </select>
      <input v-model="filters.keyword" class="input" style="flex: 1; min-width: 140px" placeholder="检索标题 / 正文关键词…" @keyup.enter="runSearch(true)" />
      <input v-model="filters.institution" class="input" style="width: 150px" placeholder="来源 / 研究机构" @keyup.enter="runSearch(true)" />
      <button class="btn btn-primary" :disabled="loading || !hostState.canCallTools" @click="runSearch(true)">
        {{ loading ? '检索中…' : '检索' }}
      </button>
      <button class="btn" :disabled="exporting || !items.length" @click="exportBriefs('csv')">导出 CSV</button>
    </div>

    <div style="display: flex; flex-direction: column; gap: 8px">
      <div v-for="it in items" :key="it.id" class="card" style="padding: 11px 13px">
        <div style="display: flex; align-items: flex-start; justify-content: space-between; gap: 10px">
          <div style="min-width: 0; flex: 1">
            <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-bottom: 4px">
              <span class="badge badge-accent">第 {{ it.issue_number }} 期</span>
              <span class="badge">{{ it.category }}</span>
              <span v-if="it.normalized_source || it.source_name" class="badge badge-success">
                {{ it.normalized_source || it.source_name }}
              </span>
              <span v-if="it.source_channel" class="badge">{{ it.source_channel }}</span>
              <span v-if="it.score !== undefined && it.score !== null" class="badge badge-warn num">
                相似度 {{ (Number(it.score) * 100).toFixed(1) }}%
              </span>
            </div>
            <div style="font-weight: 600; font-size: 13.5px; color: var(--fg-primary); line-height: 1.4">
              {{ it.title }}
            </div>
          </div>
          <div style="display: flex; gap: 5px; flex-shrink: 0">
            <button
              class="btn btn-sm"
              :class="{ 'btn-primary': isBookmarked('brief', it.id) }"
              @click="onBookmark(it)"
            >
              {{ isBookmarked('brief', it.id) ? '★ 已收藏' : '☆ 调研篮' }}
            </button>
            <button v-if="it.source_url" class="btn btn-sm" @click="openExternalUrl(it.source_url)">原文 ↗</button>
          </div>
        </div>

        <p
          style="margin: 6px 0 0; font-size: 12.2px; color: var(--fg-secondary); line-height: 1.6; white-space: pre-wrap"
        >
          {{ expandedIds.has(it.id) ? it.content : (it.content || '').slice(0, 220) + ((it.content || '').length > 220 ? '…' : '') }}
        </p>
        <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 6px; font-size: 11.5px; color: var(--fg-muted)">
          <span v-if="it.paper_institution" class="truncate" style="max-width: 75%">机构：{{ it.paper_institution }}</span>
          <span v-else />
          <button v-if="(it.content || '').length > 220" class="btn btn-sm btn-ghost" @click="toggleExpand(it.id)">
            {{ expandedIds.has(it.id) ? '收起' : '展开全文' }}
          </button>
        </div>
      </div>

      <div v-if="!loading && !items.length" class="empty-state card">暂无匹配的快报条目</div>
    </div>

    <div v-if="total > filters.limit" style="display: flex; align-items: center; justify-content: space-between; margin-top: 8px; font-size: 12px; color: var(--fg-secondary)">
      <span class="num">共 {{ total.toLocaleString() }} 条，第 {{ page }} / {{ pages }} 页</span>
      <div style="display: flex; gap: 6px">
        <button class="btn btn-sm" :disabled="loading || filters.offset <= 0" @click="filters.offset = Math.max(0, filters.offset - filters.limit); runSearch(false)">上一页</button>
        <button class="btn btn-sm" :disabled="loading || filters.offset + filters.limit >= total" @click="filters.offset += filters.limit; runSearch(false)">下一页</button>
      </div>
    </div>
  </div>
</template>
