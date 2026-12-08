<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { ProvinceOverview } from '@/lib/types';
import { getChartPalette } from '@/lib/echarts';
import { callServerTool, hostState } from '@/lib/mcpBridge';
import EChartBox from './EChartBox.vue';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  provinces?: ProvinceOverview[];
}>();

type Granularity = 'month' | 'quarter' | 'year';
type TrendSeries = {
  code: string;
  name: string;
  total: number;
  record_count: number;
  undated_count: number;
  values: number[];
  cumulative_values: number[];
};
type TrendPayload = {
  granularity: Granularity;
  date_from?: string;
  date_to?: string;
  periods: string[];
  series: TrendSeries[];
  selected_provinces?: string[];
  coverage?: { record_count: number; plotted_count: number; undated_count: number };
  caveats?: string[];
};

const loading = ref(false);
const error = ref('');
const data = ref<TrendPayload | null>(null);
const granularity = ref<Granularity>('month');
const cumulative = ref(false);
const selectedCodes = ref<string[]>([]);
let requestId = 0;

const coverage = computed(() => data.value?.coverage);
const outsideRange = computed(() => {
  const counts = coverage.value;
  return counts ? counts.record_count - counts.plotted_count - counts.undated_count : 0;
});

async function fetchTrends(): Promise<void> {
  if (!hostState.canCallTools) return;
  const currentRequest = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const args: Record<string, any> = {
      granularity: granularity.value,
    };
    if (selectedCodes.value.length) args.provinces = [...selectedCodes.value];
    if (data.value?.date_from) args.date_from = data.value.date_from;
    if (data.value?.date_to) args.date_to = data.value.date_to;
    const response = await callServerTool<TrendPayload>('dataip_province_trends', args);
    if (currentRequest === requestId) data.value = response;
  } catch {
    if (currentRequest === requestId) error.value = '无法加载时间趋势，请重试。';
  } finally {
    if (currentRequest === requestId) loading.value = false;
  }
}

watch(
  () => props.initialPayload as TrendPayload | null | undefined,
  (v) => {
    if (v && Array.isArray(v.periods)) {
      requestId++;
      loading.value = false;
      error.value = '';
      data.value = v;
      granularity.value = v.granularity || 'month';
      selectedCodes.value = v.selected_provinces || [];
    }
  },
  { immediate: true },
);

watch(
  () => hostState.canCallTools,
  (ready) => {
    if (ready && !data.value) fetchTrends();
  },
  { immediate: true },
);

function toggleProvince(code: string): void {
  const s = new Set(selectedCodes.value);
  if (s.has(code)) s.delete(code);
  else s.add(code);
  selectedCodes.value = Array.from(s);
  fetchTrends();
}

const chartOption = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const periods: string[] = data.value?.periods || [];
  const seriesRaw = data.value?.series || [];

  return {
    color: pal.colors,
    tooltip: {
      trigger: 'axis',
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    legend: {
      type: 'scroll',
      bottom: 0,
      textStyle: { color: pal.textSecondary, fontSize: 11.5 },
    },
    grid: { left: 16, right: 22, top: 20, bottom: 52, containLabel: true },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: periods,
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 11 },
    },
    series: seriesRaw.map((s) => ({
      name: s.name,
      type: 'line',
      smooth: false,
      showSymbol: periods.length <= 16,
      symbolSize: 5,
      lineStyle: { width: 2 },
      data: cumulative.value ? s.cumulative_values : s.values,
    })),
  };
});
</script>

<template>
  <div class="card">
    <div class="card-header">
      <div>
        <h3 class="card-title">多省市数据知识产权时间趋势对比</h3>
        <p class="card-subtitle">按月、季或年查看各省市的新增和累计登记量</p>
      </div>
      <div style="display: flex; flex-wrap: wrap; gap: 6px; align-items: center">
        <div class="seg-group">
          <button class="seg-btn" :class="{ active: granularity === 'month' }" @click="granularity = 'month'; fetchTrends()">按月</button>
          <button class="seg-btn" :class="{ active: granularity === 'quarter' }" @click="granularity = 'quarter'; fetchTrends()">按季</button>
          <button class="seg-btn" :class="{ active: granularity === 'year' }" @click="granularity = 'year'; fetchTrends()">按年</button>
        </div>
        <div class="seg-group">
          <button class="seg-btn" :class="{ active: !cumulative }" @click="cumulative = false">增量</button>
          <button class="seg-btn" :class="{ active: cumulative }" @click="cumulative = true">累计</button>
        </div>
      </div>
    </div>

    <div v-if="provinces?.length" style="display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 10px">
      <button
        class="pill-btn"
        :class="{ active: selectedCodes.length === 0 }"
        @click="selectedCodes = []; fetchTrends()"
      >
        全部省市
      </button>
      <button
        v-for="p in provinces"
        :key="p.code"
        class="pill-btn"
        :class="{ active: selectedCodes.includes(p.code) }"
        @click="toggleProvince(p.code)"
      >
        {{ p.code === 'shenzhen' ? '深圳' : p.name.replace(/[省市]$/, '') }}
      </button>
    </div>

    <div v-if="loading" class="empty-state"><span class="loading-bar"><span class="dot-pulse" /> 计算跨省趋势序列…</span></div>
    <div v-else-if="error" class="empty-state">
      {{ error }} <button class="btn btn-sm" @click="fetchTrends">重试</button>
    </div>
    <template v-else-if="data">
      <dl v-if="coverage" class="trend-coverage">
        <div><dt title="当前勾选省市平台的登记库总量，含日期缺失的记录">库内总记录</dt><dd>{{ coverage.record_count.toLocaleString() }}</dd></div>
        <div><dt>纳入当前趋势</dt><dd>{{ coverage.plotted_count.toLocaleString() }}</dd></div>
        <div><dt>缺少统计日期</dt><dd>{{ coverage.undated_count.toLocaleString() }}</dd></div>
        <div v-if="data.date_from || data.date_to">
          <dt>日期超出筛选范围</dt><dd>{{ outsideRange.toLocaleString() }}</dd>
        </div>
      </dl>
      <EChartBox v-if="data.periods.length" :option="chartOption" height="360px" />
      <p v-else class="empty-state">当前范围没有可绘制的登记记录。</p>
    </template>

    <div v-if="data?.caveats?.length" class="caveat-box">
      <ul>
        <li v-for="c in data.caveats" :key="c">{{ c }}</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.trend-coverage {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  margin: 12px 0;
  padding: 10px 14px;
  background: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.trend-coverage dt {
  color: var(--fg-secondary);
  font-size: 12px;
}

.trend-coverage dd {
  margin: 2px 0 0;
  font-size: 17px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
</style>
