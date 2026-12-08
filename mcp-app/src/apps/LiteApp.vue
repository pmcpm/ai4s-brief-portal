<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import {
  connectMcpApp,
  hostState,
  toastMessage,
  togglePreviewTheme,
} from '@/lib/mcpBridge';
import { refreshWorkspaceState } from '@/lib/store';
import DataipSearchPanel from '@/components/DataipSearchPanel.vue';
import DataipDetailDrawer from '@/components/DataipDetailDrawer.vue';
import ProvinceSchemaPanel from '@/components/ProvinceSchemaPanel.vue';
import BriefOverviewPanel from '@/components/BriefOverviewPanel.vue';
import BriefSearchPanel from '@/components/BriefSearchPanel.vue';
import SqlWorkbenchPanel from '@/components/SqlWorkbenchPanel.vue';

const drawerOpen = ref(false);
const drawerRecordId = ref<number | null>(null);
const drillBriefFilters = ref<{ issue_number?: number; category?: string } | undefined>(undefined);
const activeOverride = ref<'' | 'brief_search'>('');

onMounted(async () => {
  await connectMcpApp();
  await refreshWorkspaceState();
});

const tool = computed(() => hostState.toolName);
const result = computed(() => hostState.toolResult);

watch(tool, () => {
  activeOverride.value = '';
});

function openDetail(id: number): void {
  drawerRecordId.value = id;
  drawerOpen.value = true;
}

function onOpenIssueItems(issueNumber: number, category?: string): void {
  drillBriefFilters.value = { issue_number: issueNumber, category };
  activeOverride.value = 'brief_search';
}
</script>

<template>
  <div class="app-shell" :class="hostState.isInline ? 'is-inline' : 'is-full'">
    <div v-if="hostState.standalonePreview" class="app-header">
      <div class="app-brand">
        <span class="brand-mark" aria-hidden="true"></span>
        <span class="brand-title">AI4S Lite 轻量视图（独立预览）</span>
      </div>
      <button class="btn btn-sm" @click="togglePreviewTheme">切换深/浅主题</button>
    </div>

    <main class="app-main">
      <div v-if="hostState.loading && !result" class="empty-state card">
        <span class="loading-bar"><span class="dot-pulse" /> 正在获取数据…</span>
      </div>
      <div v-else-if="hostState.lastError && !result" class="card empty-state" style="color: var(--danger)">
        {{ hostState.lastError }}
      </div>

      <template v-else-if="activeOverride === 'brief_search'">
        <div style="margin-bottom: 8px">
          <button class="btn btn-sm" @click="activeOverride = ''">← 返回上层视图</button>
        </div>
        <BriefSearchPanel :initial-filters="drillBriefFilters" />
      </template>

      <DataipSearchPanel
        v-else-if="tool === 'search_dataip_records'"
        :initial-payload="result as any"
        @select-record="openDetail"
      />

      <DataipDetailDrawer
        v-else-if="tool === 'get_dataip_record_detail'"
        :open="true"
        :inline-mode="true"
        :record-id="result?.id || null"
        :initial-detail="result as any"
      />

      <ProvinceSchemaPanel
        v-else-if="tool === 'get_province_schema'"
        :initial-payload="result"
      />

      <div v-else-if="tool === 'list_brief_issues' && result" class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">AI4S 快报已发布期次列表（共 {{ result.total_returned }} 期）</h3>
            <p class="card-subtitle">点击任意期次查看当期条目</p>
          </div>
        </div>
        <div class="table-wrap" style="max-height: 360px; overflow-y: auto">
          <table class="data-table">
            <thead>
              <tr>
                <th>期号</th>
                <th>覆盖周期</th>
                <th class="text-right">收录数</th>
                <th>概述预览</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="iss in result.issues || []"
                :key="iss.id"
                class="clickable"
                @click="onOpenIssueItems(iss.number)"
              >
                <td style="white-space: nowrap"><span class="badge badge-accent">第 {{ iss.number }} 期</span></td>
                <td class="mono" style="font-size: 11.5px; white-space: nowrap">{{ iss.period_start }} ~ {{ iss.period_end }}</td>
                <td class="text-right num" style="font-weight: 600">{{ iss.item_count }}</td>
                <td style="font-size: 12px; color: var(--fg-secondary)">{{ iss.overview_preview }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <BriefOverviewPanel
        v-else-if="tool === 'get_issue_overview'"
        :initial-payload="result"
        @open-issue-items="onOpenIssueItems"
      />

      <BriefSearchPanel
        v-else-if="tool === 'search_brief_items'"
        :initial-payload="result"
      />

      <SqlWorkbenchPanel
        v-else-if="tool === 'run_readonly_sql'"
        :initial-payload="result"
        :initial-sql="hostState.toolArgs?.sql || ''"
      />

      <div v-else class="card empty-state">
        等待工具调用结果（支持数据知识产权检索与详情、AI4S 快报阅览及 SQL 查询）
      </div>
    </main>

    <DataipDetailDrawer :open="drawerOpen" :record-id="drawerRecordId" @close="drawerOpen = false" />
    <div v-if="toastMessage" class="toast">{{ toastMessage }}</div>
  </div>
</template>
