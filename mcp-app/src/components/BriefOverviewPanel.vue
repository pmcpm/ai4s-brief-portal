<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { BriefIssueItem } from '@/lib/types';
import { callServerTool, copyText, hostState, openExternalUrl } from '@/lib/mcpBridge';
import { isBookmarked, toggleBookmark } from '@/lib/store';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  issues?: BriefIssueItem[];
  initialIssueNumber?: number | null;
}>();

const emit = defineEmits<{
  (e: 'open-issue-items', issueNumber: number, category?: string): void;
}>();

const loading = ref(false);
const data = ref<Record<string, any> | null>(props.initialPayload || null);
const selectedIssue = ref<number | null>(props.initialIssueNumber || props.initialPayload?.number || null);
const expanded = ref(true);
const error = ref('');
let requestId = 0;

const catTotal = computed(() => {
  const arr = data.value?.category_counts || [];
  return arr.reduce((sum: number, c: any) => sum + Number(c.count || 0), 0);
});

const CAT_COLORS = ['#236e9f', '#2a8c82', '#c27803', '#6d5bd0', '#b85035', '#64748b'];

async function loadIssue(num: number): Promise<void> {
  if (!hostState.canCallTools) return;
  const request = ++requestId;
  selectedIssue.value = num;
  loading.value = true;
  error.value = '';
  try {
    const issue = await callServerTool('get_issue_overview', { issue_number: num });
    if (request === requestId) data.value = issue;
  } catch {
    if (request === requestId) error.value = '无法加载所选期次，请重试。';
  } finally {
    if (request === requestId) loading.value = false;
  }
}

watch(
  () => props.initialPayload,
  (v) => {
    if (v && typeof v.overview === 'string') {
      requestId++;
      data.value = v;
      selectedIssue.value = v.number;
      loading.value = false;
      error.value = '';
    }
  },
);

watch(
  () => [hostState.canCallTools, props.initialIssueNumber, props.issues?.[0]?.number] as const,
  ([ready, issueNumber, latest]) => {
    const target = issueNumber ?? selectedIssue.value ?? latest;
    if (ready && target && (target !== data.value?.number && (!loading.value || target !== selectedIssue.value))) {
      loadIssue(target);
    }
  },
  { immediate: true },
);

async function bookmarkHighlight(h: any): Promise<void> {
  await toggleBookmark({
    item_type: 'brief',
    ref_id: h.item_id,
    title: h.title,
    subtitle: `第${data.value?.number}期 / ${h.category}`,
    meta: {
      issue_number: data.value?.number,
      category: h.category,
      source_name: h.source_name,
      content_preview: h.content_preview,
    },
  });
}
</script>

<template>
  <div>
    <div v-if="issues?.length" class="toolbar" style="margin-bottom: 10px">
      <span style="font-size: 12px; color: var(--fg-muted)">切换期次：</span>
      <select
        class="select"
        :value="selectedIssue || ''"
        aria-label="切换期次"
        @change="loadIssue(Number(($event.target as HTMLSelectElement).value))"
      >
        <option v-for="iss in issues" :key="iss.id" :value="iss.number">
          第 {{ iss.number }} 期（{{ iss.period_start || '' }} ~ {{ iss.period_end || '' }}，{{ iss.item_count }} 条）
        </option>
      </select>
      <button v-if="data && !loading && !error" class="btn btn-sm" @click="emit('open-issue-items', data.number)">查看本期全部条目 →</button>
      <button v-if="data?.overview && !loading && !error" class="btn btn-sm" @click="copyText(data.overview)">复制概述原文</button>
    </div>

    <div v-if="loading" class="empty-state"><span class="loading-bar"><span class="dot-pulse" /> 加载快报期次总览…</span></div>
    <div v-else-if="error" class="empty-state">
      {{ error }} <button v-if="selectedIssue" class="btn btn-sm" @click="loadIssue(selectedIssue)">重试</button>
    </div>
    <template v-else-if="data">
      <section class="card issue-contents">
        <div class="card-header">
          <h3 class="card-title">本期要目<span v-if="data.highlights?.length">（{{ data.highlights.length }}）</span></h3>
        </div>
        <div v-if="data.highlights?.length" class="issue-highlights">
          <article
            v-for="h in data.highlights"
            :key="h.item_id"
            class="issue-highlight"
          >
            <div>
              <span class="badge badge-accent">{{ h.category }}</span>
              <h4>{{ h.title }}</h4>
            </div>
            <p v-if="h.content_preview">{{ h.content_preview }}</p>
            <div class="issue-highlight-actions">
              <button class="btn btn-sm" @click="bookmarkHighlight(h)">
                {{ isBookmarked('brief', h.item_id) ? '★ 已收藏' : '☆ 调研篮' }}
              </button>
              <button v-if="h.source_url" class="btn btn-sm" @click="openExternalUrl(h.source_url)">原文 ↗</button>
            </div>
          </article>
        </div>
        <p v-else class="empty-state">本期暂未设置要目。</p>
      </section>

      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">AI4S 快报第 {{ data.number }} 期概述</h3>
            <p class="card-subtitle">
              覆盖周期：{{ data.display_date_text || `${data.period_start || '-'} 至 ${data.period_end || '-'}` }}，共 {{ catTotal }} 条正式收录
            </p>
          </div>
          <button class="btn btn-sm" @click="expanded = !expanded">{{ expanded ? '收起正文' : '展开全文' }}</button>
        </div>

        <!-- 5-category proportional stacked bar -->
        <div v-if="data.category_counts?.length" style="margin-bottom: 12px">
          <div style="display: flex; height: 9px; border-radius: 999px; overflow: hidden; gap: 2px; margin-bottom: 7px">
            <div
              v-for="(c, i) in data.category_counts"
              :key="c.category"
              :style="{
                width: `${(c.count / catTotal) * 100}%`,
                background: CAT_COLORS[i % CAT_COLORS.length],
                cursor: 'pointer',
              }"
              :title="`${c.category}: ${c.count} 条`"
              @click="emit('open-issue-items', data.number, c.category)"
            />
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 8px">
            <button
              v-for="(c, i) in data.category_counts"
              :key="c.category"
              class="pill-btn"
              style="display: inline-flex; align-items: center; gap: 5px"
              @click="emit('open-issue-items', data.number, c.category)"
            >
              <span :style="{ width: '7px', height: '7px', borderRadius: '50%', background: CAT_COLORS[i % CAT_COLORS.length] }" />
              {{ c.category }} <strong class="num">{{ c.count }}</strong>
            </button>
          </div>
        </div>

        <div
          v-if="data.overview"
          style="white-space: pre-wrap; line-height: 1.72; font-size: 13px; color: var(--fg-primary); padding: 10px 12px; background: var(--bg-subtle); border-radius: var(--radius-sm)"
          :style="!expanded ? { maxHeight: '140px', overflow: 'hidden' } : {}"
        >
          {{ data.overview }}
        </div>
      </div>

    </template>
  </div>
</template>

<style scoped>
.issue-contents {
  margin-bottom: 12px;
}

.issue-highlights {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 360px), 1fr));
  gap: 10px;
}

.issue-highlight {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  background: var(--bg-subtle);
  border-inline-start: 3px solid var(--brand-warm);
  border-radius: var(--radius-sm);
}

.issue-highlight h4 {
  margin: 6px 0 0;
  font-size: 14px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.issue-highlight p {
  margin: 0;
  color: var(--fg-secondary);
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.issue-highlight-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: auto;
}
</style>
