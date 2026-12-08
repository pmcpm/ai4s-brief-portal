<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import type { DataipRecordItem, DataipSearchPayload, GbIndustryDef, ProvinceOverview } from '@/lib/types';
import { callServerTool, copyText, downloadTextFile, hostState, showToast } from '@/lib/mcpBridge';
import { isBookmarked, toggleBookmark } from '@/lib/store';

const props = defineProps<{
  initialPayload?: DataipSearchPayload | null;
  provinces?: ProvinceOverview[];
  gbIndustries?: GbIndustryDef[];
  initialFilters?: {
    province?: string;
    keyword?: string;
    holder?: string;
    gb_industry?: string;
    industry?: string;
  };
}>();

const emit = defineEmits<{
  (e: 'select-record', id: number): void;
  (e: 'inspect-holder', holder: string): void;
}>();

const filters = reactive({
  province: props.initialFilters?.province || '',
  keyword: props.initialFilters?.keyword || '',
  holder: props.initialFilters?.holder || '',
  gb_industry: props.initialFilters?.gb_industry || '',
  industry: props.initialFilters?.industry || '',
  date_from: '',
  date_to: '',
  limit: 20,
  offset: 0,
});

const loading = ref(false);
const exporting = ref(false);
const error = ref('');
const data = ref<DataipSearchPayload | null>(props.initialPayload || null);

const currentPage = computed(() => Math.floor((data.value?.offset || 0) / (data.value?.limit || 20)) + 1);
const totalPages = computed(() => Math.max(1, Math.ceil((data.value?.total || 0) / (data.value?.limit || 20))));

async function runSearch(resetOffset = true): Promise<void> {
  if (resetOffset) filters.offset = 0;
  if (!hostState.canCallTools) return;
  loading.value = true;
  error.value = '';
  try {
    const args: Record<string, any> = {
      limit: filters.limit,
      offset: filters.offset,
    };
    if (filters.province) args.province = filters.province;
    if (filters.keyword.trim()) args.keyword = filters.keyword.trim();
    if (filters.holder.trim()) args.holder = filters.holder.trim();
    if (filters.gb_industry) args.gb_industry = filters.gb_industry;
    if (filters.industry.trim()) args.industry = filters.industry.trim();
    if (filters.date_from) args.date_from = filters.date_from;
    if (filters.date_to) args.date_to = filters.date_to;
    data.value = await callServerTool<DataipSearchPayload>('search_dataip_records', args);
  } catch (err: any) {
    error.value = String(err?.message || err || '检索失败');
  } finally {
    loading.value = false;
  }
}

watch(
  () => props.initialPayload,
  (val) => {
    if (val) data.value = val;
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
    filters.province = nf.province || '';
    filters.keyword = nf.keyword || '';
    filters.holder = nf.holder || '';
    filters.gb_industry = nf.gb_industry || '';
    filters.industry = nf.industry || '';
    runSearch(true);
  },
  { deep: true },
);

function nextPage(delta: number): void {
  const next = Math.max(0, filters.offset + delta * filters.limit);
  if (data.value && next >= data.value.total) return;
  filters.offset = next;
  runSearch(false);
}

async function onBookmark(row: DataipRecordItem): Promise<void> {
  await toggleBookmark({
    item_type: 'dataip',
    ref_id: row.id,
    title: row.title || row.registration_number || `记录 #${row.id}`,
    subtitle: `${row.province_name} / ${row.holder || '-'}`,
    meta: {
      province_code: row.province_code,
      province_name: row.province_name,
      registration_number: row.registration_number,
      holder: row.holder,
      industry: (row.gb_industries && row.gb_industries.join(' / ')) || row.industry,
      registered_on: row.registered_on,
    },
  });
}

async function exportResults(fmt: 'csv' | 'markdown'): Promise<void> {
  if (!hostState.canCallTools) {
    const items = data.value?.items || [];
    const lines = items.map((r) => `- ${r.province_name} | ${r.title} | ${r.holder} | ${r.registered_on || '-'}`);
    await copyText(lines.join('\n'));
    return;
  }
  exporting.value = true;
  try {
    const args: Record<string, any> = {
      kind: 'dataip_search',
      format: fmt,
      max_rows: 500,
    };
    if (filters.province) args.province = filters.province;
    if (filters.keyword.trim()) args.keyword = filters.keyword.trim();
    if (filters.holder.trim()) args.holder = filters.holder.trim();
    if (filters.industry.trim()) args.industry = filters.industry.trim();
    if (filters.date_from) args.date_from = filters.date_from;
    if (filters.date_to) args.date_to = filters.date_to;
    const res = await callServerTool<{ filename: string; content_text: string; row_count: number }>('app_export_data', args);
    if (fmt === 'csv') {
      const ok = downloadTextFile(res.filename, res.content_text, 'text/csv;charset=utf-8');
      if (!ok) await copyText(res.content_text);
    } else {
      await copyText(res.content_text);
      showToast(`已复制 ${res.row_count} 条 Markdown 表格`);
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
      <select v-if="provinces?.length" v-model="filters.province" class="select" @change="runSearch(true)">
        <option value="">全部省市</option>
        <option v-for="p in provinces" :key="p.code" :value="p.code">{{ p.name }} ({{ p.record_count.toLocaleString() }})</option>
      </select>
      <select v-if="gbIndustries?.length" v-model="filters.gb_industry" class="select" style="max-width: 200px" @change="runSearch(true)">
        <option value="">全部国标行业门类</option>
        <option v-for="g in gbIndustries" :key="g.code" :value="g.code">{{ g.label }}</option>
      </select>
      <input v-model="filters.keyword" class="input" style="flex: 1; min-width: 140px" placeholder="关键词：名称 / 登记号 / 主体…" @keyup.enter="runSearch(true)" />
      <input v-model="filters.holder" class="input" style="width: 150px" placeholder="登记主体" @keyup.enter="runSearch(true)" />
      <button class="btn btn-primary" :disabled="loading || !hostState.canCallTools" @click="runSearch(true)">
        {{ loading ? '检索中…' : '检索' }}
      </button>
      <button class="btn" :disabled="exporting || !(data?.items?.length)" @click="exportResults('csv')">导出 CSV</button>
      <button class="btn" :disabled="exporting || !(data?.items?.length)" @click="exportResults('markdown')">复制 MD</button>
    </div>

    <div v-if="error" class="caveat-box" style="border-left-color: var(--danger); color: var(--danger)">{{ error }}</div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th style="width: 36px">收藏</th>
            <th>省市</th>
            <th>数据知识产权名称</th>
            <th>登记主体</th>
            <th>行业（国标归并 / 原始）</th>
            <th style="width: 96px">发布日期</th>
            <th style="width: 72px">状态</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in data?.items || []" :key="row.id" class="clickable" @click="emit('select-record', row.id)">
            <td @click.stop>
              <button
                class="btn btn-sm btn-ghost"
                :style="{ color: isBookmarked('dataip', row.id) ? 'var(--amber)' : 'var(--fg-muted)', padding: '2px 5px' }"
                :title="isBookmarked('dataip', row.id) ? '移出调研篮' : '加入调研篮'"
                @click="onBookmark(row)"
              >
                {{ isBookmarked('dataip', row.id) ? '★' : '☆' }}
              </button>
            </td>
            <td style="white-space: nowrap"><span class="badge">{{ row.province_name }}</span></td>
            <td>
              <div style="font-weight: 500; color: var(--fg-primary)">{{ row.title || '-' }}</div>
              <div class="mono" style="font-size: 11px; color: var(--fg-muted)">{{ row.registration_number || row.certificate_number || '' }}</div>
            </td>
            <td>
              <span
                style="cursor: pointer; text-decoration: underline dotted var(--line-strong)"
                title="点击查看主体画像"
                @click.stop="row.holder && emit('inspect-holder', row.holder)"
              >
                {{ row.holder || '-' }}
              </span>
            </td>
            <td>
              <div v-if="row.gb_industries?.length" style="display: flex; flex-wrap: wrap; gap: 3px">
                <span v-for="g in row.gb_industries" :key="g" class="badge badge-accent">{{ g }}</span>
              </div>
              <span v-else-if="row.industry" style="font-size: 11.5px; color: var(--fg-secondary)">{{ row.industry }}</span>
              <span v-else style="font-size: 11.5px; color: var(--fg-muted)">未披露</span>
            </td>
            <td class="num mono" style="font-size: 11.5px; white-space: nowrap">{{ row.registered_on || '-' }}</td>
            <td style="white-space: nowrap; font-size: 11.5px; color: var(--fg-secondary)">{{ row.status || '-' }}</td>
          </tr>
          <tr v-if="!loading && !(data?.items?.length)">
            <td colspan="7" class="empty-state">暂无匹配记录，可调整省市或关键词条件重新检索</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="data" style="display: flex; align-items: center; justify-content: space-between; margin-top: 8px; font-size: 12px; color: var(--fg-secondary)">
      <span class="num">
        共 <strong>{{ data.total.toLocaleString() }}</strong> 条，当前第 {{ currentPage }} / {{ totalPages }} 页（点击任意行查看记录详情）
      </span>
      <div style="display: flex; gap: 6px">
        <button class="btn btn-sm" :disabled="loading || filters.offset <= 0 || !hostState.canCallTools" @click="nextPage(-1)">上一页</button>
        <button class="btn btn-sm" :disabled="loading || filters.offset + filters.limit >= data.total || !hostState.canCallTools" @click="nextPage(1)">下一页</button>
      </div>
    </div>
  </div>
</template>
