<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { getChartPalette } from '@/lib/echarts';
import { callServerTool, hostState, openExternalUrl } from '@/lib/mcpBridge';
import { isBookmarked, toggleBookmark } from '@/lib/store';
import EChartBox from './EChartBox.vue';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  categories?: { key: string; name: string }[];
  initialQuery?: string;
}>();

const query = ref(props.initialQuery || props.initialPayload?.query || '');
const category = ref(props.initialPayload?.category || '');
const topK = ref(20);
const loading = ref(false);
const error = ref('');
const data = ref<Record<string, any> | null>(props.initialPayload || null);

async function runLandscape(): Promise<void> {
  if (!query.value.trim() || !hostState.canCallTools) return;
  loading.value = true;
  error.value = '';
  try {
    const args: Record<string, any> = { query: query.value.trim(), top_k: topK.value };
    if (category.value) args.category = category.value;
    data.value = await callServerTool('brief_semantic_landscape', args);
  } catch (err: any) {
    error.value = String(err?.message || err || '语义调研检索失败');
  } finally {
    loading.value = false;
  }
}

watch(
  () => props.initialPayload,
  (v) => {
    if (v && Array.isArray(v.items)) {
      data.value = v;
      if (v.query) query.value = v.query;
    }
  },
);

watch(
  () => props.initialQuery,
  (q) => {
    if (q && q !== query.value) {
      query.value = q;
      runLandscape();
    }
  },
);

const issueTimelineOption = computed(() => {
  const pal = getChartPalette(hostState.theme);
  const byIssue: any[] = data.value?.by_issue || [];
  return {
    tooltip: {
      trigger: 'axis',
      backgroundColor: pal.tooltipBg,
      borderColor: pal.tooltipBorder,
      textStyle: { color: pal.textPrimary, fontSize: 12 },
    },
    grid: { left: 36, right: 12, top: 14, bottom: 26 },
    xAxis: {
      type: 'category',
      data: byIssue.map((x) => x.label),
      axisLine: { lineStyle: { color: pal.axisLine } },
      axisLabel: { color: pal.textSecondary, fontSize: 10.5 },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      splitLine: { lineStyle: { color: pal.splitLine } },
      axisLabel: { color: pal.textMuted, fontSize: 10.5 },
    },
    series: [
      {
        name: '召回条目数',
        type: 'bar',
        barMaxWidth: 20,
        itemStyle: { color: pal.colors[0], borderRadius: [3, 3, 0, 0] },
        data: byIssue.map((x) => x.count),
      },
    ],
  };
});

async function bookmarkItem(it: any): Promise<void> {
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

async function addAllToBasket(): Promise<void> {
  for (const it of (data.value?.items || []).slice(0, 10)) {
    if (!isBookmarked('brief', it.id)) {
      await bookmarkItem(it);
    }
  }
}
</script>

<template>
  <div>
    <div class="card" style="margin-bottom: 12px">
      <div class="toolbar" style="margin-bottom: 0">
        <input
          v-model="query"
          class="input"
          style="flex: 1; min-width: 180px"
          placeholder="输入自然语言调研主题（如：蛋白质结构预测大模型 / 核聚变 AI 控制 / 具身智能实验室）…"
          @keyup.enter="runLandscape"
        />
        <select v-if="categories?.length" v-model="category" class="select">
          <option value="">全部分类</option>
          <option v-for="c in categories" :key="c.key" :value="c.name">{{ c.name }}</option>
        </select>
        <select v-model.number="topK" class="select" style="width: 94px">
          <option :value="10">Top 10</option>
          <option :value="20">Top 20</option>
          <option :value="30">Top 30</option>
        </select>
        <button class="btn btn-primary" :disabled="loading || !query.trim() || !hostState.canCallTools" @click="runLandscape">
          {{ loading ? '检索中…' : '语义调研' }}
        </button>
      </div>
      <div v-if="error" class="caveat-box" style="border-left-color: var(--danger); color: var(--danger)">{{ error }}</div>
      <div v-if="data?.fallback_note" class="caveat-box">{{ data.fallback_note }}</div>
    </div>

    <template v-if="data">
      <div v-if="data.by_issue?.length" class="grid-2" style="margin-bottom: 12px">
        <div class="card">
          <div class="card-header" style="margin-bottom: 4px">
            <h3 class="card-title">主题跨期分布时间轴</h3>
            <span class="badge badge-accent">{{ data.mode === 'keyword_fallback' ? '关键词检索' : '语义检索' }}</span>
          </div>
          <EChartBox :option="issueTimelineOption" height="175px" />
        </div>
        <div class="card">
          <div class="card-header" style="margin-bottom: 8px">
            <h3 class="card-title">分类与渠道构成（共召回 {{ data.returned }} 条）</h3>
            <button v-if="data.items?.length" class="btn btn-sm" @click="addAllToBasket">批量收藏前 10 条</button>
          </div>
          <div style="margin-bottom: 8px">
            <div style="font-size: 11.5px; color: var(--fg-muted); margin-bottom: 4px">分类分布：</div>
            <div style="display: flex; flex-wrap: wrap; gap: 5px">
              <span v-for="c in data.by_category || []" :key="c.category" class="badge badge-accent">{{ c.category }}: {{ c.count }}</span>
            </div>
          </div>
          <div>
            <div style="font-size: 11.5px; color: var(--fg-muted); margin-bottom: 4px">高频规范来源：</div>
            <div style="display: flex; flex-wrap: wrap; gap: 5px">
              <span v-for="s in (data.by_source || []).slice(0, 8)" :key="s.source" class="badge">{{ s.source }} ({{ s.count }})</span>
            </div>
          </div>
        </div>
      </div>

      <div style="display: flex; flex-direction: column; gap: 8px">
        <div v-for="it in data.items || []" :key="it.id" class="card" style="padding: 10px 13px">
          <div style="display: flex; justify-content: space-between; gap: 10px; align-items: flex-start">
            <div style="min-width: 0; flex: 1">
              <div style="display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 4px">
                <span v-if="it.score !== null && it.score !== undefined" class="badge badge-warn num">
                  匹配 {{ (Number(it.score) * 100).toFixed(1) }}%
                </span>
                <span class="badge badge-accent">第 {{ it.issue_number }} 期</span>
                <span class="badge">{{ it.category }}</span>
                <span v-if="it.normalized_source || it.source_name" class="badge badge-success">
                  {{ it.normalized_source || it.source_name }}
                </span>
              </div>
              <div style="font-weight: 600; font-size: 13px">{{ it.title }}</div>
            </div>
            <div style="display: flex; gap: 5px; flex-shrink: 0">
              <button
                class="btn btn-sm"
                :class="{ 'btn-primary': isBookmarked('brief', it.id) }"
                @click="bookmarkItem(it)"
              >
                {{ isBookmarked('brief', it.id) ? '★ 已收藏' : '☆ 调研篮' }}
              </button>
              <button v-if="it.source_url" class="btn btn-sm" @click="openExternalUrl(it.source_url)">原文 ↗</button>
            </div>
          </div>
          <p style="margin: 5px 0 0; font-size: 12px; color: var(--fg-secondary); line-height: 1.55">{{ it.content }}</p>
        </div>
      </div>
    </template>

    <div v-else class="card empty-state">
      输入任意 AI for Science 研究方向，系统将跨期召回相关快报并展示时间与来源分布，支持一键加入调研篮辅助撰写综述。
    </div>
  </div>
</template>
