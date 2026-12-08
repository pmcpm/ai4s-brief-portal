<script setup lang="ts">
import { computed, ref } from 'vue';
import type { UserBookmark } from '@/lib/types';
import {
  attachContextToNextMessage,
  copyText,
  hostState,
  sendMessageToConversation,
} from '@/lib/mcpBridge';
import { clearBookmarks, formatBookmarksAsContext, toggleBookmark, workspaceStore } from '@/lib/store';

const emit = defineEmits<{
  (e: 'open-dataip-detail', id: number): void;
}>();

const filterType = ref<'all' | 'dataip' | 'brief'>('all');
const selectedIds = ref<Set<number>>(new Set());

const filtered = computed(() => {
  if (filterType.value === 'all') return workspaceStore.bookmarks;
  return workspaceStore.bookmarks.filter((b) => b.item_type === filterType.value);
});

const effectiveSelection = computed<UserBookmark[]>(() => {
  if (selectedIds.value.size === 0) return filtered.value;
  return filtered.value.filter((b) => selectedIds.value.has(b.id));
});

function toggleSelect(id: number): void {
  const s = new Set(selectedIds.value);
  if (s.has(id)) s.delete(id);
  else s.add(id);
  selectedIds.value = s;
}

async function onAttachContext(): Promise<void> {
  if (!effectiveSelection.value.length) return;
  await attachContextToNextMessage(formatBookmarksAsContext(effectiveSelection.value));
}

async function onSendAnalyze(mode: 'compare_dataip' | 'review_briefs'): Promise<void> {
  const list = effectiveSelection.value;
  if (!list.length) return;
  const ctx = formatBookmarksAsContext(list);
  const prompt =
    mode === 'compare_dataip'
      ? `请基于以下我从 AI4S 调研篮选中的数据知识产权记录，对比它们的登记主体、行业场景、地区分布特征并提炼关键发现：\n\n${ctx}`
      : `请基于以下我从 AI4S 调研篮选中的科技快报条目，按发展脉络与核心技术突破整理一份严谨的专题研究综述（标注期号与来源）：\n\n${ctx}`;
  await sendMessageToConversation(prompt);
}

async function onCopyMarkdown(): Promise<void> {
  if (!effectiveSelection.value.length) return;
  await copyText(formatBookmarksAsContext(effectiveSelection.value));
}
</script>

<template>
  <div>
    <div class="card" style="margin-bottom: 12px">
      <div class="card-header">
        <div>
          <h3 class="card-title">个人调研篮</h3>
          <p class="card-subtitle">
            已收藏 {{ workspaceStore.bookmarks.length }} 条（勾选部分条目可精准反哺；未勾选时默认作用于当前列表全部条目）
          </p>
        </div>
        <div class="seg-group">
          <button class="seg-btn" :class="{ active: filterType === 'all' }" @click="filterType = 'all'">全部</button>
          <button class="seg-btn" :class="{ active: filterType === 'dataip' }" @click="filterType = 'dataip'">
            数据知识产权 ({{ workspaceStore.bookmarks.filter((b) => b.item_type === 'dataip').length }})
          </button>
          <button class="seg-btn" :class="{ active: filterType === 'brief' }" @click="filterType = 'brief'">
            AI4S 快报 ({{ workspaceStore.bookmarks.filter((b) => b.item_type === 'brief').length }})
          </button>
        </div>
      </div>

      <div class="toolbar" style="margin-bottom: 0">
        <button
          v-if="hostState.canUpdateContext"
          class="btn btn-primary"
          :disabled="!effectiveSelection.length"
          @click="onAttachContext"
        >
          挂载到下轮对话 ({{ effectiveSelection.length }})
        </button>
        <button
          v-if="hostState.canSendMessage"
          class="btn"
          :disabled="!effectiveSelection.some((b) => b.item_type === 'dataip')"
          @click="onSendAnalyze('compare_dataip')"
        >
          一键让 Agent 对比 DataIP
        </button>
        <button
          v-if="hostState.canSendMessage"
          class="btn"
          :disabled="!effectiveSelection.some((b) => b.item_type === 'brief')"
          @click="onSendAnalyze('review_briefs')"
        >
          一键让 Agent 撰写快报综述
        </button>
        <button class="btn" :disabled="!effectiveSelection.length" @click="onCopyMarkdown">复制 Markdown 清单</button>
        <button
          class="btn btn-danger"
          style="margin-left: auto"
          :disabled="!workspaceStore.bookmarks.length"
          @click="clearBookmarks(filterType === 'all' ? '' : filterType)"
        >
          清空当前分类
        </button>
      </div>
    </div>

    <div v-if="!filtered.length" class="card empty-state">
      调研篮暂无收藏条目。你可以在数据知识产权检索表、详情抽屉或 AI4S 快报/语义检索结果中点击「☆ 调研篮」一键加入。
    </div>

    <div v-else style="display: flex; flex-direction: column; gap: 8px">
      <div
        v-for="bm in filtered"
        :key="bm.id"
        class="card"
        style="padding: 10px 13px; display: flex; align-items: flex-start; gap: 10px"
      >
        <input
          type="checkbox"
          :checked="selectedIds.has(bm.id)"
          style="margin-top: 4px; accent-color: var(--accent)"
          @change="toggleSelect(bm.id)"
        />
        <div style="min-width: 0; flex: 1">
          <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 3px">
            <span class="badge" :class="bm.item_type === 'dataip' ? 'badge-accent' : 'badge-success'">
              {{ bm.item_type === 'dataip' ? '数据知识产权' : 'AI4S 快报' }}
            </span>
            <span style="font-size: 11.5px; color: var(--fg-muted)">{{ bm.subtitle }}</span>
          </div>
          <div style="font-weight: 600; font-size: 13px">{{ bm.title }}</div>
        </div>
        <div style="display: flex; gap: 5px; flex-shrink: 0">
          <button
            v-if="bm.item_type === 'dataip'"
            class="btn btn-sm"
            @click="emit('open-dataip-detail', bm.ref_id)"
          >
            详情
          </button>
          <button
            class="btn btn-sm btn-ghost"
            style="color: var(--danger)"
            @click="toggleBookmark({ item_type: bm.item_type, ref_id: bm.ref_id, title: bm.title })"
          >
            移出
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
