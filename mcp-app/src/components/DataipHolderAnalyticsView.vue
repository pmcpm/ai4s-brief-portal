<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import type { ProvinceOverview } from '@/lib/types';
import { getChartPalette } from '@/lib/echarts';
import { callServerTool, hostState } from '@/lib/mcpBridge';
import EChartBox from './EChartBox.vue';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  provinces?: ProvinceOverview[];
  initialHolder?: string;
}>();

const emit = defineEmits<{
  (e: 'select-record', id: number): void;
  (e: 'search-holder', holder: string): void;
}>();

const loading = ref(false);
const province = ref('');
const holderQuery = ref(props.initialHolder || '');
const data = ref<Record<string, any> | null>(props.initialPayload || null);

async function fetchHolders(targetHolder?: string): Promise<void> {
  if (!hostState.canCallTools) return;
  if (targetHolder !== undefined) holderQuery.value = targetHolder;
  loading.value = true;
  try {
    const args: Record<string, any> = { top_n: 20 };
    if (province.value) args.province = province.value;
    if (holderQuery.value.trim()) args.holder = holderQuery.value.trim();
    data.value = await callServerTool('dataip_holder_analytics', args);
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  if (!data.value && hostState.canCallTools) fetchHolders();
});

watch(
  () => props.initialPayload,
  (v) => {
    if (v && v.concentration) data.value = v;
  },
);

watch(
  () => props.initialHolder,
  (h) => {
    if (h) fetchHolders(h);
  },
);

const distOption = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const buckets: any[] = data.value?.distribution_buckets || [];
  return {
    tooltip: {
      trigger: 'axis',
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    grid: { left: 48, right: 16, top: 20, bottom: 30 },
    xAxis: {
      type: 'category',
      data: buckets.map((b) => b.bucket),
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 11, interval: 0 },
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 11 },
    },
    series: [
      {
        name: '登记主体数',
        type: 'bar',
        barMaxWidth: 28,
        itemStyle: { color: pal.colors[1], borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', color: pal.textSecondary, fontSize: 11 },
        data: buckets.map((b) => b.holders),
      },
    ],
  };
});

const profileTimelineOption = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const byMonth: any[] = data.value?.holder_profile?.by_month || [];
  return {
    tooltip: {
      trigger: 'axis',
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    grid: { left: 38, right: 14, top: 14, bottom: 26 },
    xAxis: {
      type: 'category',
      data: byMonth.map((m) => m.month),
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 10.5 },
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 10.5 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 16,
        itemStyle: { color: pal.colors[0], borderRadius: [3, 3, 0, 0] },
        data: byMonth.map((m) => m.count),
      },
    ],
  };
});
</script>

<template>
  <div>
    <div class="toolbar">
      <select v-if="provinces?.length" v-model="province" class="select" @change="fetchHolders()">
        <option value="">全部省市</option>
        <option v-for="p in provinces" :key="p.code" :value="p.code">{{ p.name }}</option>
      </select>
      <input
        v-model="holderQuery"
        class="input"
        style="flex: 1; min-width: 180px"
        placeholder="输入登记主体名称查看深度画像（或点击下方排行榜）…"
        @keyup.enter="fetchHolders()"
      />
      <button class="btn btn-primary" :disabled="loading || !hostState.canCallTools" @click="fetchHolders()">
        {{ loading ? '分析中…' : '分析主体画像' }}
      </button>
      <button v-if="holderQuery" class="btn" @click="holderQuery = ''; fetchHolders('')">清除画像</button>
    </div>

    <div v-if="data?.concentration" class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">去重登记主体总数</div>
        <div class="kpi-value">{{ data.concentration.unique_holders.toLocaleString() }}</div>
        <div class="kpi-note">覆盖 {{ data.concentration.total_records.toLocaleString() }} 条有主体记录</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">CR5 / CR10 集中度</div>
        <div class="kpi-value" style="font-size: 18px">
          {{ (data.concentration.cr5_share * 100).toFixed(1) }}% / {{ (data.concentration.cr10_share * 100).toFixed(1) }}%
        </div>
        <div class="kpi-note">Top 20 占比 {{ (data.concentration.cr20_share * 100).toFixed(1) }}%</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">单条长尾主体占比</div>
        <div class="kpi-value" style="font-size: 18px">
          {{ (data.concentration.single_record_holder_share * 100).toFixed(1) }}%
        </div>
        <div class="kpi-note">{{ data.concentration.single_record_holders.toLocaleString() }} 个主体仅登记 1 条</div>
      </div>
    </div>

    <!-- Holder Profile Panel when selected -->
    <div v-if="data?.holder_profile" class="card" style="margin-bottom: 12px; border-color: var(--accent-border)">
      <div class="card-header">
        <div>
          <h3 class="card-title">主体画像：{{ data.holder_profile.query }}</h3>
          <p class="card-subtitle">
            匹配 {{ data.holder_profile.matched_records }} 条记录{{ data.holder_profile.truncated_at_300 ? '（仅抽样最近 300 条）' : '' }}
          </p>
        </div>
        <button class="btn btn-sm" @click="emit('search-holder', data.holder_profile.query)">在检索表查看全部 →</button>
      </div>
      <div class="grid-equal">
        <div>
          <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px">省市与行业构成</div>
          <div style="display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 8px">
            <span v-for="p in data.holder_profile.by_province" :key="p.name" class="badge badge-accent">
              {{ p.name }}: {{ p.count }}
            </span>
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 5px">
            <span v-for="i in data.holder_profile.by_industry" :key="i.name" class="badge">
              {{ i.name }} ({{ i.count }})
            </span>
          </div>
        </div>
        <div>
          <div style="font-size: 12px; font-weight: 600; margin-bottom: 4px">按月登记节奏</div>
          <EChartBox :option="profileTimelineOption" height="160px" />
        </div>
      </div>
      <div v-if="data.holder_profile.sample_records?.length" class="table-wrap" style="margin-top: 10px; max-height: 210px; overflow-y: auto">
        <table class="data-table">
          <thead>
            <tr>
              <th>省市</th>
              <th>数据知识产权名称</th>
              <th>发布日期</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in data.holder_profile.sample_records"
              :key="r.id"
              class="clickable"
              @click="emit('select-record', r.id)"
            >
              <td style="white-space: nowrap"><span class="badge">{{ r.province_name }}</span></td>
              <td>{{ r.title }}</td>
              <td class="mono num" style="font-size: 11.5px; white-space: nowrap">{{ r.registered_on || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="data" class="grid-2">
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">头部登记主体排行（Top {{ data.top_holders?.length || 0 }}）</h3>
            <p class="card-subtitle">点击任意主体生成深度画像</p>
          </div>
        </div>
        <div class="table-wrap" style="max-height: 360px; overflow-y: auto">
          <table class="data-table">
            <thead>
              <tr>
                <th style="width: 34px">#</th>
                <th>登记主体</th>
                <th class="text-right">条数</th>
                <th>主要省市 / 行业</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(h, i) in data.top_holders || []"
                :key="h.holder"
                class="clickable"
                @click="fetchHolders(h.holder)"
              >
                <td class="num" style="color: var(--fg-muted)">{{ i + 1 }}</td>
                <td style="font-weight: 500">{{ h.holder }}</td>
                <td class="text-right num" style="font-weight: 600">{{ h.count.toLocaleString() }}</td>
                <td style="font-size: 11.5px; color: var(--fg-secondary)">
                  {{ (h.provinces || []).join('、') }}
                  <div style="color: var(--fg-muted)">{{ h.primary_industry }}</div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">主体登记频次长尾分布</h3>
            <p class="card-subtitle">各登记数量区间对应的主体数量</p>
          </div>
        </div>
        <EChartBox :option="distOption" height="340px" />
      </div>
    </div>
  </div>
</template>
