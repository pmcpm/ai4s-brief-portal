<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { callServerTool, hostState } from '@/lib/mcpBridge';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
}>();

const emit = defineEmits<{
  (e: 'drill-cell', payload: { province: string; gb_industry?: string; industry?: string }): void;
}>();

const loading = ref(false);
const data = ref<Record<string, any> | null>(props.initialPayload || null);
const mode = ref<'normalized' | 'raw'>((props.initialPayload?.mode as any) || 'normalized');
const metric = ref<'count' | 'share'>('share');

async function fetchMatrix(): Promise<void> {
  if (!hostState.canCallTools) return;
  loading.value = true;
  try {
    data.value = await callServerTool('dataip_province_industry_matrix', {
      mode: mode.value,
      top_n: mode.value === 'normalized' ? 20 : 14,
    });
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  if (!data.value && hostState.canCallTools) fetchMatrix();
});

watch(
  () => props.initialPayload,
  (v) => {
    if (v && Array.isArray(v.cells)) {
      data.value = v;
      mode.value = v.mode || 'normalized';
    }
  },
);

const cellMap = computed(() => {
  const m = new Map<string, any>();
  for (const c of data.value?.cells || []) {
    m.set(`${c.province_code}::${c.industry_code}`, c);
  }
  return m;
});

const maxMetric = computed(() => {
  let mx = 0.0001;
  for (const c of data.value?.cells || []) {
    if (c.is_na) continue;
    const v = metric.value === 'share' ? Number(c.share || 0) : Number(c.count || 0);
    if (v > mx) mx = v;
  }
  return mx;
});

function cellBg(cell: any): Record<string, string> {
  if (!cell || cell.is_na) return {};
  const v = metric.value === 'share' ? Number(cell.share || 0) : Number(cell.count || 0);
  if (v <= 0) return {};
  const ratio = Math.min(1, Math.pow(v / maxMetric.value, 0.55));
  const isDark = hostState.theme === 'dark';
  const alpha = (0.1 + ratio * 0.62).toFixed(2);
  return {
    background: isDark ? `rgba(91, 164, 212, ${alpha})` : `rgba(35, 110, 159, ${alpha})`,
    color: ratio > 0.58 ? '#ffffff' : 'var(--fg-primary)',
    fontWeight: ratio > 0.35 ? '600' : '400',
  };
}

function onCellClick(pcode: string, icode: string, cell: any): void {
  if (!cell || cell.is_na || !cell.count) return;
  if (mode.value === 'normalized') {
    emit('drill-cell', { province: pcode, gb_industry: icode });
  } else {
    emit('drill-cell', { province: pcode, industry: icode });
  }
}
</script>

<template>
  <div class="card">
    <div class="card-header">
      <div>
        <h3 class="card-title">省市 × 行业交叉热力矩阵</h3>
        <p class="card-subtitle">
          {{ mode === 'normalized' ? '国标 GB/T 4754 20 门类动态归并（多标签拆分计数）' : '数据库原始行业值 Top 14' }}，灰斜纹为源站未披露行业（N/A），点击有值单元格下钻
        </p>
      </div>
      <div style="display: flex; flex-wrap: wrap; gap: 6px; align-items: center">
        <div class="seg-group">
          <button class="seg-btn" :class="{ active: mode === 'normalized' }" @click="mode = 'normalized'; fetchMatrix()">国标20门类</button>
          <button class="seg-btn" :class="{ active: mode === 'raw' }" @click="mode = 'raw'; fetchMatrix()">原始字段</button>
        </div>
        <div class="seg-group">
          <button class="seg-btn" :class="{ active: metric === 'share' }" @click="metric = 'share'">省内占比</button>
          <button class="seg-btn" :class="{ active: metric === 'count' }" @click="metric = 'count'">绝对条数</button>
        </div>
      </div>
    </div>

    <div v-if="loading" class="empty-state"><span class="loading-bar"><span class="dot-pulse" /> 生成跨省行业热力矩阵…</span></div>
    <div v-else-if="data" class="table-wrap" style="max-height: 460px; overflow: auto">
      <table class="data-table">
        <thead>
          <tr>
            <th style="min-width: 112px; position: sticky; left: 0; z-index: 2">省市（覆盖率）</th>
            <th
              v-for="ind in data.industries || []"
              :key="ind.code"
              class="text-right"
              style="min-width: 78px; max-width: 108px; white-space: normal; line-height: 1.25; font-size: 11px"
              :title="`${ind.label}（合计 ${ind.total}）`"
            >
              {{ mode === 'normalized' ? `${ind.code} ${ind.name.slice(0, 6)}` : ind.name.slice(0, 8) }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="p in data.provinces || []" :key="p.code">
            <td style="position: sticky; left: 0; background: var(--bg-surface); z-index: 1; white-space: nowrap; border-right: 1px solid var(--line-primary)">
              <div style="font-weight: 500">{{ p.name }}</div>
              <div class="num" style="font-size: 10.5px; color: var(--fg-muted)">
                覆盖 {{ Math.round((p.coverage_rate || 0) * 100) }}%
                <span v-if="p.multi_industry_records > 0">（多标签 {{ p.multi_industry_records }}）</span>
              </div>
            </td>
            <td
              v-for="ind in data.industries || []"
              :key="`${p.code}-${ind.code}`"
              :class="[
                cellMap.get(`${p.code}::${ind.code}`)?.is_na ? 'na-cell' : 'text-right num',
              ]"
              :style="[
                cellBg(cellMap.get(`${p.code}::${ind.code}`)),
                { cursor: cellMap.get(`${p.code}::${ind.code}`)?.count ? 'pointer' : 'default', fontSize: '11.5px' },
              ]"
              :title="
                cellMap.get(`${p.code}::${ind.code}`)?.is_na
                  ? `${p.name} 未公开行业字段（N/A）`
                  : `${p.name} / ${ind.label}：${cellMap.get(`${p.code}::${ind.code}`)?.count || 0} 条（省内占比 ${((cellMap.get(`${p.code}::${ind.code}`)?.share || 0) * 100).toFixed(1)}%）`
              "
              @click="onCellClick(p.code, ind.code, cellMap.get(`${p.code}::${ind.code}`))"
            >
              <template v-if="cellMap.get(`${p.code}::${ind.code}`)?.is_na">N/A</template>
              <template v-else-if="metric === 'share'">
                {{ (cellMap.get(`${p.code}::${ind.code}`)?.count || 0) > 0 ? `${((cellMap.get(`${p.code}::${ind.code}`)?.share || 0) * 100).toFixed(1)}%` : '0' }}
              </template>
              <template v-else>
                {{ (cellMap.get(`${p.code}::${ind.code}`)?.count || 0).toLocaleString() }}
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="data?.caveats?.length" class="caveat-box">
      <ul>
        <li v-for="c in data.caveats" :key="c">{{ c }}</li>
      </ul>
    </div>
  </div>
</template>
