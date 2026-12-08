<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { DataipDetailPayload } from '@/lib/types';
import { callServerTool, copyText, openExternalUrl, showToast } from '@/lib/mcpBridge';
import { isBookmarked, toggleBookmark } from '@/lib/store';

const props = defineProps<{
  open: boolean;
  recordId: number | null;
  initialDetail?: DataipDetailPayload | null;
  inlineMode?: boolean;
}>();

const emit = defineEmits<{
  (e: 'close'): void;
}>();

const loading = ref(false);
const error = ref('');
const detail = ref<DataipDetailPayload | null>(props.initialDetail || null);
const activeKind = ref('__fields__');

const detailKinds = computed(() => Object.keys(detail.value?.details || {}));

const flatFields = computed(() => {
  const f = detail.value?.fields || {};
  return Object.entries(f).filter(([, v]) => v !== null && v !== '' && v !== undefined);
});

async function loadDetail(id: number): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    const res = await callServerTool<DataipDetailPayload>('get_dataip_record_detail', {
      record_id: id,
      detail_limit: 50,
    });
    detail.value = res;
    activeKind.value = '__fields__';
  } catch (err: any) {
    error.value = String(err?.message || err || '加载详情失败');
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.open, props.recordId, props.initialDetail] as const,
  ([open, rid, init]) => {
    if (init && (!rid || init.id === rid)) {
      detail.value = init;
      activeKind.value = '__fields__';
      return;
    }
    if ((open || props.inlineMode) && rid) {
      loadDetail(rid);
    }
  },
  { immediate: true },
);

function formatVal(v: any): string {
  if (v === null || v === undefined) return '-';
  if (typeof v === 'object') return JSON.stringify(v, null, 2);
  return String(v);
}

async function onToggleBookmark(): Promise<void> {
  if (!detail.value) return;
  await toggleBookmark({
    item_type: 'dataip',
    ref_id: detail.value.id,
    title: detail.value.title || detail.value.registration_number || `记录 #${detail.value.id}`,
    subtitle: `${detail.value.province_name} / ${detail.value.holder || '未知主体'}`,
    meta: {
      province_code: detail.value.province_code,
      province_name: detail.value.province_name,
      registration_number: detail.value.registration_number,
      certificate_number: detail.value.certificate_number,
      holder: detail.value.holder,
      industry: detail.value.industry,
      registered_on: detail.value.registered_on,
    },
  });
}

async function copyCitation(): Promise<void> {
  if (!detail.value) return;
  const d = detail.value;
  const md = [
    `### ${d.title || '数据知识产权记录'}`,
    `- **省市**：${d.province_name}`,
    `- **登记号**：\`${d.registration_number || '-'}\` | **证书号**：\`${d.certificate_number || '-'}\``,
    `- **登记主体**：${d.holder || '-'}`,
    `- **登记/发证日期**：${d.registered_on || '-'}`,
    `- **行业**：${d.industry || '未披露'} | **状态**：${d.status || '-'}`,
  ].join('\n');
  await copyText(md);
}
</script>

<template>
  <component :is="inlineMode ? 'div' : 'div'" v-if="inlineMode || open" :class="inlineMode ? 'card' : 'drawer-backdrop'" @click.self="!inlineMode && emit('close')">
    <div :class="inlineMode ? '' : 'drawer-panel'">
      <div :class="inlineMode ? 'card-header' : 'drawer-head'">
        <div style="min-width: 0; flex: 1">
          <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 4px">
            <span v-if="detail" class="badge badge-accent">{{ detail.province_name }}</span>
            <span v-if="detail?.status" class="badge">{{ detail.status }}</span>
            <span v-if="detail?.registered_on" class="badge num">{{ detail.registered_on }}</span>
          </div>
          <h3 class="card-title" style="font-size: 14.5px; line-height: 1.4">
            {{ detail?.title || (loading ? '正在加载记录详情…' : '数据知识产权详情') }}
          </h3>
        </div>
        <div style="display: flex; align-items: center; gap: 6px; flex-shrink: 0">
          <button v-if="detail" class="btn btn-sm" :class="{ 'btn-primary': isBookmarked('dataip', detail.id) }" @click="onToggleBookmark">
            {{ isBookmarked('dataip', detail.id) ? '★ 已收藏' : '☆ 调研篮' }}
          </button>
          <button v-if="detail" class="btn btn-sm" @click="copyCitation">复制摘要</button>
          <button v-if="!inlineMode" class="btn btn-sm" @click="emit('close')">关闭</button>
        </div>
      </div>

      <div :class="inlineMode ? '' : 'drawer-body'">
        <div v-if="loading" class="empty-state">
          <span class="loading-bar"><span class="dot-pulse" /> 正在加载记录详情…</span>
        </div>
        <div v-else-if="error" class="empty-state" style="color: var(--danger)">{{ error }}</div>
        <template v-else-if="detail">
          <div class="kpi-grid" style="grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); margin-top: 8px">
            <div class="kpi-card">
              <div class="kpi-label">登记主体</div>
              <div style="font-weight: 600; font-size: 12.5px; word-break: break-word">{{ detail.holder || '-' }}</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-label">登记号 / 证书号</div>
              <div class="mono" style="font-size: 11.5px; word-break: break-all">
                {{ detail.registration_number || '-' }}
                <div v-if="detail.certificate_number && detail.certificate_number !== detail.registration_number" style="color: var(--fg-muted)">
                  {{ detail.certificate_number }}
                </div>
              </div>
            </div>
            <div class="kpi-card">
              <div class="kpi-label">所属行业（原始）</div>
              <div style="font-size: 12px; word-break: break-word">{{ detail.industry || '未披露' }}</div>
            </div>
          </div>

          <div v-if="detail.source_url" style="margin-bottom: 10px">
            <button class="btn btn-sm" @click="openExternalUrl(detail.source_url)">打开官方公示源链接 ↗</button>
          </div>

          <div class="subtab-bar" style="margin-bottom: 10px">
            <button class="pill-btn" :class="{ active: activeKind === '__fields__' }" @click="activeKind = '__fields__'">
              主表扩展字段 ({{ flatFields.length }})
            </button>
            <button
              v-for="k in detailKinds"
              :key="k"
              class="pill-btn"
              :class="{ active: activeKind === k }"
              @click="activeKind = k"
            >
              {{ k }} ({{ detail.details[k]?.length || 0 }})
            </button>
          </div>

          <div v-if="activeKind === '__fields__'" class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th style="width: 34%">字段名</th>
                  <th>字段值</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="[k, v] in flatFields" :key="k">
                  <td class="mono" style="font-size: 11.5px; color: var(--fg-secondary); word-break: break-word">{{ k }}</td>
                  <td style="white-space: pre-wrap; word-break: break-word; font-size: 12px">{{ formatVal(v) }}</td>
                </tr>
                <tr v-if="!flatFields.length">
                  <td colspan="2" class="empty-state">暂无更多主表扩展字段</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-else class="table-wrap">
            <table v-if="(detail.details[activeKind] || []).length" class="data-table">
              <thead>
                <tr>
                  <th v-for="col in Object.keys(detail.details[activeKind][0] || {})" :key="col">{{ col }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, idx) in detail.details[activeKind]" :key="idx">
                  <td v-for="col in Object.keys(detail.details[activeKind][0] || {})" :key="col" style="word-break: break-word; font-size: 12px">
                    {{ formatVal(row[col]) }}
                  </td>
                </tr>
              </tbody>
            </table>
            <div v-else class="empty-state">该明细分组暂无记录</div>
          </div>
        </template>
      </div>
    </div>
  </component>
</template>
