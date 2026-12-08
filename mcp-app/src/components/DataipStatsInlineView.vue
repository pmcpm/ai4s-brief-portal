<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { getChartPalette } from '@/lib/echarts';
import { callServerTool, hostState } from '@/lib/mcpBridge';
import EChartBox from './EChartBox.vue';

const props = defineProps<{
  initialPayload: Record<string, any>;
}>();

const emit = defineEmits<{
  (e: 'drill-filter', args: Record<string, any>): void;
}>();

const loading = ref(false);
const data = ref<Record<string, any>>(props.initialPayload);

const DIMS = [
  { key: 'province', label: '省市' },
  { key: 'month', label: '月度' },
  { key: 'year', label: '年度' },
  { key: 'industry', label: '行业' },
  { key: 'holder', label: '主体' },
  { key: 'status', label: '状态' },
];

watch(
  () => props.initialPayload,
  (v) => {
    if (v) data.value = v;
  },
);

async function switchDim(dim: string): Promise<void> {
  if (!hostState.canCallTools) return;
  loading.value = true;
  try {
    data.value = await callServerTool('aggregate_dataip_stats', {
      group_by: dim,
      top_n: dim === 'month' || dim === 'year' ? 100 : 20,
    });
  } finally {
    loading.value = false;
  }
}

const buckets = computed<any[]>(() => {
  return Array.isArray(data.value?.buckets) ? data.value.buckets : [];
});

const option = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const g = data.value?.group_by || 'province';
  const isTime = g === 'month' || g === 'year';

  if (isTime) {
    return {
      tooltip: {
        trigger: 'axis',
        backgroundColor: pal.tooltipBg,
        borderColor: pal.tooltipBorder,
        textStyle: { color: pal.textPrimary, fontSize: 12 },
      },
      grid: { left: 52, right: 18, top: 20, bottom: 38 },
      xAxis: {
        type: 'category',
        data: buckets.value.map((b) => b.key),
        axisLine: { lineStyle: { color: pal.axisLine } },
        axisLabel: { color: pal.textSecondary, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: pal.splitLine } },
        axisLabel: { color: pal.textMuted, fontSize: 11 },
      },
      series: [
        {
          type: 'line',
          smooth: 0.25,
          symbolSize: 5,
          data: buckets.value.map((b) => b.count),
          lineStyle: { width: 2.2, color: pal.colors[0] },
          itemStyle: { color: pal.colors[0] },
          areaStyle: {
            color: pal.isDark ? 'rgba(91,164,212,0.14)' : 'rgba(35,110,159,0.10)',
          },
        },
      ],
    };
  }

  const top = buckets.value.slice(0, 15).reverse();
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    grid: { left: 150, right: 42, top: 10, bottom: 24 },
    xAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 11 },
    },
    yAxis: {
      type: 'category',
      data: top.map((b) => (String(b.key).length > 16 ? String(b.key).slice(0, 16) + '…' : String(b.key))),
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 11 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 16,
        itemStyle: { color: pal.colors[0], borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', color: pal.textSecondary, fontSize: 11 },
        data: top.map((b) => ({ value: b.count, rawKey: b.key })),
      },
    ],
  };
});

function onClick(params: any): void {
  const key = params?.data?.rawKey || params?.name;
  const g = data.value?.group_by;
  if (!key || key === '（空）') return;
  if (g === 'province') emit('drill-filter', { province: key });
  else if (g === 'holder') emit('drill-filter', { holder: key });
  else if (g === 'industry') emit('drill-filter', { industry: key });
}
</script>

<template>
  <div class="card">
    <div class="card-header">
      <div>
        <h3 class="card-title">数据知识产权多维聚合统计（{{ data.province || '全部省市' }}）</h3>
        <p class="card-subtitle">点击图柱可直接按对应条件检索明细</p>
      </div>
      <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
        <div v-if="hostState.canCallTools" class="seg-group">
          <button
            v-for="d in DIMS"
            :key="d.key"
            class="seg-btn"
            :class="{ active: data.group_by === d.key }"
            @click="switchDim(d.key)"
          >
            {{ d.label }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="loading" class="empty-state"><span class="loading-bar"><span class="dot-pulse" /> 重新聚合统计中…</span></div>
    <EChartBox v-else :option="option" height="330px" @chart-click="onClick" />
  </div>
</template>
