<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { getChartPalette } from '@/lib/echarts';
import { callServerTool, hostState } from '@/lib/mcpBridge';
import EChartBox from './EChartBox.vue';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
}>();

const emit = defineEmits<{
  (e: 'search-briefs', filters: { issue_number?: number; category?: string; institution?: string }): void;
}>();

const loading = ref(false);
const data = ref<Record<string, any> | null>(props.initialPayload || null);
const activeChannel = ref<string>('全部');

const CAT_COLORS = ['#236e9f', '#2a8c82', '#c27803', '#6d5bd0', '#b85035', '#64748b'];

async function loadTrends(channel = activeChannel.value): Promise<void> {
  activeChannel.value = channel;
  if (!hostState.canCallTools) return;
  loading.value = true;
  try {
    data.value = await callServerTool('brief_temporal_trends', {
      channel: channel === '全部' ? '' : channel,
      top_n: 15,
    });
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  if (!data.value && hostState.canCallTools) loadTrends();
});

watch(
  () => props.initialPayload,
  (v) => {
    if (v && Array.isArray(v.issues) && v.paper_institutions) {
      data.value = v;
      activeChannel.value = v.channel_filter || '全部';
    }
  },
);

const categoryTotals = computed(() => {
  const cats: string[] = data.value?.categories || [];
  const issues: any[] = data.value?.issues || [];
  const totals = cats.map((cat) => ({
    category: cat,
    count: issues.reduce((acc, i) => acc + Number(i.by_category?.[cat] || 0), 0),
  }));
  return totals.filter((x) => x.count > 0);
});

const categorySum = computed(() =>
  categoryTotals.value.reduce((acc, x) => acc + x.count, 0) || 1,
);

const sourceOption = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const top: any[] = [...(data.value?.top_sources || [])].slice(0, 14).reverse();
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    grid: { left: 152, right: 40, top: 10, bottom: 20 },
    xAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 11 },
    },
    yAxis: {
      type: 'category',
      data: top.map((s) => (s.name.length > 14 ? s.name.slice(0, 14) + '…' : s.name)),
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: '收录条数',
        type: 'bar',
        barMaxWidth: 16,
        itemStyle: { color: pal.colors[0], borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', color: pal.textSecondary, fontSize: 11 },
        data: top.map((s) => ({ value: s.total, rawName: s.name })),
      },
    ],
  };
});

const paperInstOption = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const top: any[] = [...(data.value?.paper_institutions?.top_institutions || [])].slice(0, 14).reverse();
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    grid: { left: 148, right: 36, top: 10, bottom: 20 },
    xAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 11 },
    },
    yAxis: {
      type: 'category',
      data: top.map((s) => (s.name.length > 13 ? s.name.slice(0, 13) + '…' : s.name)),
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: '署名论文数',
        type: 'bar',
        barMaxWidth: 16,
        itemStyle: { color: pal.colors[1], borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', color: pal.textSecondary, fontSize: 11 },
        data: top.map((s) => ({ value: s.count, rawName: s.name })),
      },
    ],
  };
});

function onSourceClick(params: any): void {
  const name = params?.data?.rawName;
  if (name && !name.includes('未标注')) {
    emit('search-briefs', { institution: name });
  }
}
</script>

<template>
  <div>
    <div v-if="loading && !data" class="empty-state card"><span class="loading-bar"><span class="dot-pulse" /> 正在统计快报来源与机构分布…</span></div>
    <template v-else-if="data">
      <!-- Compact KPI & Cumulative Section Distribution -->
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">已发布快报期次</div>
          <div class="kpi-value">{{ data.total_issues }} 期</div>
          <div class="kpi-note">正式发布累计统计</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">累计收录条目</div>
          <div class="kpi-value">{{ data.total_items?.toLocaleString() }}</div>
          <div class="kpi-note">覆盖 5 大固定监测板块</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">学术与预印本来源</div>
          <div class="kpi-value">
            {{ ((data.channels || []).find((c: any) => c.channel === '学术期刊与预印本')?.count || 0).toLocaleString() }}
          </div>
          <div class="kpi-note">arXiv、Nature、Science 等</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">论文机构标注样本</div>
          <div class="kpi-value">{{ data.paper_institutions?.total_tagged_items || 0 }} 条</div>
          <div class="kpi-note">
            覆盖第 {{ (data.paper_institutions?.covered_issues || []).join('、') || '-' }} 期
          </div>
        </div>
      </div>

      <div class="grid-equal" style="margin-bottom: 12px">
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">高频信息来源排行</h3>
              <p class="card-subtitle">按渠道分组查看，点击图柱直接检索对应快报</p>
            </div>
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 8px">
            <button
              class="pill-btn"
              :class="{ active: activeChannel === '全部' }"
              @click="loadTrends('全部')"
            >
              全部
            </button>
            <button
              v-for="ch in data.channels || []"
              :key="ch.channel"
              class="pill-btn"
              :class="{ active: activeChannel === ch.channel }"
              @click="loadTrends(ch.channel)"
            >
              {{ ch.channel }} ({{ ch.count }})
            </button>
          </div>
          <EChartBox :option="sourceOption" height="360px" @chart-click="onSourceClick" />
        </div>

        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">高产研究机构排行（论文署名）</h3>
              <p class="card-subtitle">
                覆盖第 {{ (data.paper_institutions?.covered_issues || []).join('、') || '-' }} 期，点击图柱检索相关论文
              </p>
            </div>
            <span class="badge badge-accent">单篇去重，中科院按研究所统计</span>
          </div>
          <EChartBox :option="paperInstOption" height="360px" @chart-click="onSourceClick" />
        </div>
      </div>

      <!-- Compact Single-Row Cumulative Category Bar (replaces redundant 27-issue stacked bar) -->
      <div v-if="categoryTotals.length" class="card" style="padding: 11px 14px">
        <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 6px">
          <span style="font-size: 12.5px; font-weight: 600">全库各板块累计收录分布</span>
          <span style="font-size: 11.5px; color: var(--fg-muted)">点击板块胶囊筛选该板块全部条目</span>
        </div>
        <div style="display: flex; height: 9px; border-radius: 999px; overflow: hidden; gap: 2px; margin-bottom: 8px">
          <div
            v-for="(c, i) in categoryTotals"
            :key="c.category"
            :style="{
              width: `${(c.count / categorySum) * 100}%`,
              background: CAT_COLORS[i % CAT_COLORS.length],
              cursor: 'pointer',
            }"
            :title="`${c.category}: ${c.count} 条 (${((c.count / categorySum) * 100).toFixed(1)}%)`"
            @click="emit('search-briefs', { category: c.category })"
          />
        </div>
        <div style="display: flex; flex-wrap: wrap; gap: 7px">
          <button
            v-for="(c, i) in categoryTotals"
            :key="c.category"
            class="pill-btn"
            style="display: inline-flex; align-items: center; gap: 5px"
            @click="emit('search-briefs', { category: c.category })"
          >
            <span :style="{ width: '7px', height: '7px', borderRadius: '50%', background: CAT_COLORS[i % CAT_COLORS.length] }" />
            {{ c.category }}
            <strong class="num">{{ c.count.toLocaleString() }}</strong>
            <span class="num" style="color: var(--fg-muted)">({{ ((c.count / categorySum) * 100).toFixed(1) }}%)</span>
          </button>
        </div>
      </div>
    </template>
  </div>
</template>
