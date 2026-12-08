<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import type { BootstrapPayload } from '@/lib/types';
import {
  callServerTool,
  connectMcpApp,
  hostState,
  toastMessage,
  togglePreviewTheme,
} from '@/lib/mcpBridge';
import { workspaceStore } from '@/lib/store';
import { DEMO_BOOTSTRAP } from '@/lib/demoData';

import DataipMapOverview from '@/components/DataipMapOverview.vue';
import DataipStatsInlineView from '@/components/DataipStatsInlineView.vue';
import DataipTrendsView from '@/components/DataipTrendsView.vue';
import DataipIndustryMatrixView from '@/components/DataipIndustryMatrixView.vue';
import DataipHolderAnalyticsView from '@/components/DataipHolderAnalyticsView.vue';
import DataipSchemaMatrixView from '@/components/DataipSchemaMatrixView.vue';
import DataipSearchPanel from '@/components/DataipSearchPanel.vue';
import DataipDetailDrawer from '@/components/DataipDetailDrawer.vue';
import BriefOverviewPanel from '@/components/BriefOverviewPanel.vue';
import BriefTrendsView from '@/components/BriefTrendsView.vue';
import BriefSemanticLandscapeView from '@/components/BriefSemanticLandscapeView.vue';
import BriefSearchPanel from '@/components/BriefSearchPanel.vue';
import SqlWorkbenchPanel from '@/components/SqlWorkbenchPanel.vue';
import ResearchBasketPanel from '@/components/ResearchBasketPanel.vue';

const bootstrap = ref<BootstrapPayload | null>(null);
const bootstrapping = ref(false);

// Navigation state for full workbench
const fullMode = ref(false);
const activeTab = ref<'dataip' | 'brief' | 'sql' | 'basket'>('dataip');
const dataipSubtab = ref<'map' | 'trends' | 'matrix' | 'holders' | 'schema' | 'search'>('map');
const briefSubtab = ref<'overview' | 'trends' | 'semantic' | 'search'>('overview');

// Cross-panel drill-down states
const dataipSearchFilters = ref<Record<string, any> | undefined>(undefined);
const holderFocus = ref('');
const briefIssueFocus = ref<number | null>(null);
const briefSearchFilters = ref<Record<string, any> | undefined>(undefined);
const semanticQueryFocus = ref('');

// Slide-over record detail drawer
const drawerOpen = ref(false);
const drawerRecordId = ref<number | null>(null);

async function loadBootstrap(): Promise<void> {
  if (bootstrap.value || bootstrapping.value) return;
  if (hostState.standalonePreview) {
    bootstrap.value = DEMO_BOOTSTRAP;
    workspaceStore.ownerName = DEMO_BOOTSTRAP.owner_name;
    workspaceStore.bookmarks = [...DEMO_BOOTSTRAP.bookmarks];
    workspaceStore.sqlBookmarks = [...DEMO_BOOTSTRAP.sql_bookmarks];
    fullMode.value = true;
    return;
  }
  if (!hostState.canCallTools) return;
  bootstrapping.value = true;
  try {
    const res = await callServerTool<BootstrapPayload>('app_workbench_bootstrap', {});
    bootstrap.value = res;
    workspaceStore.ownerName = res.owner_name || '';
    workspaceStore.bookmarks = res.bookmarks || [];
    workspaceStore.sqlBookmarks = res.sql_bookmarks || [];
    workspaceStore.loaded = true;
    if (!briefIssueFocus.value && res.issues?.length) {
      briefIssueFocus.value = res.issues[0].number;
    }
  } catch {
    // Graceful degradation if bootstrap unavailable
  } finally {
    bootstrapping.value = false;
  }
}

onMounted(async () => {
  await connectMcpApp();
  await loadBootstrap();
});

const tool = computed(() => hostState.toolName);
const result = computed(() => hostState.toolResult);

// Route incoming tool results cleanly
watch(
  () => [hostState.toolName, hostState.toolResult] as const,
  ([t, res]) => {
    if (!res) return;
    if (t === 'open_ai4s_workbench' || !hostState.isInline) {
      fullMode.value = true;
      loadBootstrap();
    }
    if (t === 'open_ai4s_workbench' && res.initial_state) {
      const st = res.initial_state;
      if (st.tab && ['dataip', 'brief', 'sql', 'basket'].includes(st.tab)) {
        activeTab.value = st.tab;
      }
      if (st.subtab) {
        if (['map', 'trends', 'matrix', 'holders', 'schema', 'search'].includes(st.subtab)) {
          dataipSubtab.value = st.subtab;
        }
        if (['overview', 'trends', 'semantic', 'search'].includes(st.subtab)) {
          briefSubtab.value = st.subtab;
        }
      }
      if (st.province) {
        activeTab.value = 'dataip';
        dataipSubtab.value = 'search';
        dataipSearchFilters.value = { province: st.province };
      }
      if (st.holder) {
        activeTab.value = 'dataip';
        dataipSubtab.value = 'holders';
        holderFocus.value = st.holder;
      }
      if (st.issue_number) {
        activeTab.value = 'brief';
        briefSubtab.value = 'overview';
        briefIssueFocus.value = Number(st.issue_number);
      }
      if (st.query) {
        activeTab.value = 'brief';
        briefSubtab.value = 'semantic';
        semanticQueryFocus.value = st.query;
      }
    }
  },
  { immediate: true },
);

const isWorkbenchShell = computed(() => {
  return fullMode.value || !hostState.isInline || tool.value === 'open_ai4s_workbench' || hostState.standalonePreview;
});

function expandToWorkbench(
  tab: 'dataip' | 'brief' | 'sql' | 'basket',
  subtab?: string,
): void {
  fullMode.value = true;
  activeTab.value = tab;
  if (tab === 'dataip' && subtab) dataipSubtab.value = subtab as any;
  if (tab === 'brief' && subtab) briefSubtab.value = subtab as any;
  loadBootstrap();
}

function drillDataipProvince(code: string): void {
  expandToWorkbench('dataip', 'search');
  dataipSearchFilters.value = { province: code };
}

function drillDataipFilter(args: Record<string, any>): void {
  expandToWorkbench('dataip', 'search');
  dataipSearchFilters.value = { ...args };
}

function inspectHolder(holder: string): void {
  expandToWorkbench('dataip', 'holders');
  holderFocus.value = holder;
}

function openRecordDetail(id: number): void {
  drawerRecordId.value = id;
  drawerOpen.value = true;
}

function drillBriefSearch(filters: Record<string, any>): void {
  expandToWorkbench('brief', 'search');
  briefSearchFilters.value = { ...filters };
}

function openIssueItems(issueNumber: number, category?: string): void {
  drillBriefSearch({ issue_number: issueNumber, category: category || '' });
}
</script>

<template>
  <div class="app-shell" :class="isWorkbenchShell && !hostState.isInline ? 'is-full' : 'is-inline'">
    <!-- Full Workbench Sticky Header -->
    <header v-if="isWorkbenchShell" class="app-header">
      <div class="app-brand">
        <span class="brand-mark" aria-hidden="true"></span>
        <span class="brand-title">AI4S 数据知识产权与快报工作台</span>
        <span v-if="workspaceStore.ownerName" class="brand-sub">（{{ workspaceStore.ownerName }}）</span>
      </div>

      <nav class="tab-bar">
        <button class="tab-btn" :class="{ active: activeTab === 'dataip' }" @click="activeTab = 'dataip'">
          数据知识产权
        </button>
        <button class="tab-btn" :class="{ active: activeTab === 'brief' }" @click="activeTab = 'brief'">
          AI4S 快报
        </button>
        <button class="tab-btn" :class="{ active: activeTab === 'sql' }" @click="activeTab = 'sql'">
          SQL 查询
        </button>
        <button class="tab-btn" :class="{ active: activeTab === 'basket' }" @click="activeTab = 'basket'">
          调研篮
          <span v-if="workspaceStore.bookmarks.length" class="badge badge-accent num" style="padding: 0 6px">
            {{ workspaceStore.bookmarks.length }}
          </span>
        </button>
        <button v-if="hostState.standalonePreview" class="btn btn-sm" style="margin-left: 6px" @click="togglePreviewTheme">
          {{ hostState.theme === 'dark' ? '☀ 浅色' : '☾ 深色' }}
        </button>
      </nav>
    </header>

    <main class="app-main">
      <!-- COMPACT INLINE DISPATCH MODE (when embedded inline from a specific analytics tool) -->
      <template v-if="!isWorkbenchShell">
        <div v-if="hostState.loading && !result" class="card empty-state">
          <span class="loading-bar"><span class="dot-pulse" /> 正在计算可视化分析结果…</span>
        </div>
        <template v-else-if="result">
          <div style="display: flex; justify-content: flex-end; margin-bottom: 6px">
            <button class="btn btn-sm" @click="expandToWorkbench(tool.startsWith('brief') || tool.includes('brief') ? 'brief' : 'dataip')">
              展开完整四板块工作台 ↗
            </button>
          </div>

          <DataipMapOverview
            v-if="tool === 'dataip_overview'"
            :overview="result as any"
            :compact="true"
            @drill-province="drillDataipProvince"
          />
          <DataipStatsInlineView
            v-else-if="tool === 'aggregate_dataip_stats'"
            :initial-payload="result"
            @drill-filter="drillDataipFilter"
          />
          <DataipTrendsView
            v-else-if="tool === 'dataip_province_trends'"
            :initial-payload="result"
            :provinces="bootstrap?.overview?.provinces"
          />
          <DataipIndustryMatrixView
            v-else-if="tool === 'dataip_province_industry_matrix'"
            :initial-payload="result"
            @drill-cell="drillDataipFilter"
          />
          <DataipHolderAnalyticsView
            v-else-if="tool === 'dataip_holder_analytics'"
            :initial-payload="result"
            :provinces="bootstrap?.overview?.provinces"
            @select-record="openRecordDetail"
            @search-holder="(h: string) => drillDataipFilter({ holder: h })"
          />
          <DataipSchemaMatrixView
            v-else-if="tool === 'dataip_schema_matrix'"
            :initial-payload="result"
          />
          <BriefTrendsView
            v-else-if="tool === 'brief_temporal_trends'"
            :initial-payload="result"
            @search-briefs="drillBriefSearch"
          />
          <BriefSemanticLandscapeView
            v-else-if="tool === 'brief_semantic_landscape' || tool === 'semantic_search_briefs'"
            :initial-payload="result"
            :categories="bootstrap?.categories"
          />
        </template>
      </template>

      <!-- FULL 4-TAB WORKBENCH MODE -->
      <template v-else>
        <div v-if="bootstrapping && !bootstrap && !result" class="card empty-state">
          <span class="loading-bar"><span class="dot-pulse" /> 正在初始化 AI4S 可视化工作台…</span>
        </div>

        <!-- TAB 1: DataIP -->
        <template v-else-if="activeTab === 'dataip'">
          <div class="subtab-bar">
            <button class="pill-btn" :class="{ active: dataipSubtab === 'map' }" @click="dataipSubtab = 'map'">全国地图与总览</button>
            <button class="pill-btn" :class="{ active: dataipSubtab === 'trends' }" @click="dataipSubtab = 'trends'">多省时间趋势</button>
            <button class="pill-btn" :class="{ active: dataipSubtab === 'matrix' }" @click="dataipSubtab = 'matrix'">省市 × 行业矩阵</button>
            <button class="pill-btn" :class="{ active: dataipSubtab === 'holders' }" @click="dataipSubtab = 'holders'">头部主体画像</button>
            <button class="pill-btn" :class="{ active: dataipSubtab === 'schema' }" @click="dataipSubtab = 'schema'">15 省字段规范</button>
            <button class="pill-btn" :class="{ active: dataipSubtab === 'search' }" @click="dataipSubtab = 'search'">记录检索与明细</button>
          </div>

          <DataipMapOverview
            v-if="dataipSubtab === 'map' && (bootstrap?.overview || result?.overview)"
            :overview="(bootstrap?.overview || result?.overview) as any"
            @drill-province="drillDataipProvince"
          />
          <DataipTrendsView
            v-else-if="dataipSubtab === 'trends'"
            :initial-payload="tool === 'dataip_province_trends' ? result : null"
            :provinces="bootstrap?.overview?.provinces"
          />
          <DataipIndustryMatrixView
            v-else-if="dataipSubtab === 'matrix'"
            :initial-payload="tool === 'dataip_province_industry_matrix' ? result : null"
            @drill-cell="drillDataipFilter"
          />
          <DataipHolderAnalyticsView
            v-else-if="dataipSubtab === 'holders'"
            :initial-payload="tool === 'dataip_holder_analytics' ? result : null"
            :provinces="bootstrap?.overview?.provinces"
            :initial-holder="holderFocus"
            @select-record="openRecordDetail"
            @search-holder="(h: string) => drillDataipFilter({ holder: h })"
          />
          <DataipSchemaMatrixView
            v-else-if="dataipSubtab === 'schema'"
            :initial-payload="tool === 'dataip_schema_matrix' ? result : null"
          />
          <DataipSearchPanel
            v-else-if="dataipSubtab === 'search'"
            :provinces="bootstrap?.overview?.provinces"
            :gb-industries="bootstrap?.gb_industries"
            :initial-filters="dataipSearchFilters"
            @select-record="openRecordDetail"
            @inspect-holder="inspectHolder"
          />
        </template>

        <!-- TAB 2: AI4S Briefs -->
        <template v-else-if="activeTab === 'brief'">
          <div class="subtab-bar">
            <button class="pill-btn" :class="{ active: briefSubtab === 'overview' }" @click="briefSubtab = 'overview'">期次阅览室</button>
            <button class="pill-btn" :class="{ active: briefSubtab === 'trends' }" @click="briefSubtab = 'trends'">来源与机构分析</button>
            <button class="pill-btn" :class="{ active: briefSubtab === 'semantic' }" @click="briefSubtab = 'semantic'">语义主题调研</button>
            <button class="pill-btn" :class="{ active: briefSubtab === 'search' }" @click="briefSubtab = 'search'">全库条目检索</button>
          </div>

          <BriefOverviewPanel
            v-if="briefSubtab === 'overview'"
            :initial-payload="tool === 'get_issue_overview' ? result : null"
            :issues="bootstrap?.issues"
            :initial-issue-number="briefIssueFocus"
            @open-issue-items="openIssueItems"
          />
          <BriefTrendsView
            v-else-if="briefSubtab === 'trends'"
            :initial-payload="tool === 'brief_temporal_trends' ? result : null"
            @search-briefs="drillBriefSearch"
          />
          <BriefSemanticLandscapeView
            v-else-if="briefSubtab === 'semantic'"
            :initial-payload="tool === 'brief_semantic_landscape' ? result : null"
            :categories="bootstrap?.categories"
            :initial-query="semanticQueryFocus"
          />
          <BriefSearchPanel
            v-else-if="briefSubtab === 'search'"
            :issues="bootstrap?.issues"
            :categories="bootstrap?.categories"
            :initial-filters="briefSearchFilters"
          />
        </template>

        <!-- TAB 3: Controlled Readonly SQL -->
        <SqlWorkbenchPanel v-else-if="activeTab === 'sql'" />

        <!-- TAB 4: Research Basket -->
        <ResearchBasketPanel
          v-else-if="activeTab === 'basket'"
          @open-dataip-detail="openRecordDetail"
        />
      </template>
    </main>

    <DataipDetailDrawer :open="drawerOpen" :record-id="drawerRecordId" @close="drawerOpen = false" />
    <div v-if="toastMessage" class="toast">{{ toastMessage }}</div>
  </div>
</template>
