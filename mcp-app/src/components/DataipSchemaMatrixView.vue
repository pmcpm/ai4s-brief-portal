<script setup lang="ts">
import { onMounted, ref, watch } from 'vue';
import { callServerTool, hostState } from '@/lib/mcpBridge';
import ProvinceSchemaPanel from './ProvinceSchemaPanel.vue';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
}>();

const loading = ref(false);
const data = ref<Record<string, any> | null>(props.initialPayload || null);
const inspectProvince = ref('');

async function loadMatrix(): Promise<void> {
  if (!hostState.canCallTools) return;
  loading.value = true;
  try {
    data.value = await callServerTool('dataip_schema_matrix', {});
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  if (!data.value && hostState.canCallTools) loadMatrix();
});

watch(
  () => props.initialPayload,
  (v) => {
    if (v && Array.isArray(v.core_fields)) data.value = v;
  },
);

function covStyle(val: number): Record<string, string> {
  if (val <= 0) return { color: 'var(--fg-muted)' };
  const isDark = hostState.theme === 'dark';
  if (val >= 0.95) {
    return {
      background: isDark ? 'rgba(76, 195, 138, 0.2)' : 'rgba(31, 122, 83, 0.14)',
      color: 'var(--success)',
      fontWeight: '600',
    };
  }
  if (val >= 0.5) {
    return {
      background: isDark ? 'rgba(91, 164, 212, 0.2)' : 'rgba(35, 110, 159, 0.13)',
      color: 'var(--accent)',
      fontWeight: '600',
    };
  }
  return {
    background: 'var(--amber-soft)',
    color: 'var(--amber)',
  };
}
</script>

<template>
  <div>
    <div class="card" style="margin-bottom: 12px">
      <div class="card-header">
        <div>
          <h3 class="card-title">15 省市字段公开规范与覆盖率横向矩阵</h3>
          <p class="card-subtitle">面向制度与数据治理比较研究，点击任意省市行展开该省完整细分字段字典</p>
        </div>
      </div>

      <div v-if="loading" class="empty-state"><span class="loading-bar"><span class="dot-pulse" /> 计算 15 省字段覆盖矩阵…</span></div>
      <div v-else-if="data" class="table-wrap" style="max-height: 440px; overflow: auto">
        <table class="data-table">
          <thead>
            <tr>
              <th>省市</th>
              <th class="text-right">记录数</th>
              <th>官方字典</th>
              <th v-for="f in data.core_fields || []" :key="f.key" class="text-right">{{ f.label }}</th>
              <th>关联明细类型</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="p in data.provinces || []"
              :key="p.code"
              class="clickable"
              :style="inspectProvince === p.code ? { background: 'var(--accent-soft)' } : {}"
              @click="inspectProvince = p.code"
            >
              <td style="font-weight: 600; white-space: nowrap">{{ p.name }}</td>
              <td class="text-right num">{{ p.total_records.toLocaleString() }}</td>
              <td>
                <span class="badge" :class="p.has_official_dict ? 'badge-success' : ''">
                  {{ p.has_official_dict ? '官方提供数据字典' : '实存抽样' }}
                </span>
              </td>
              <td
                v-for="f in data.core_fields || []"
                :key="`${p.code}-${f.key}`"
                class="text-right num"
                :style="covStyle(p.core_field_coverage?.[f.key] || 0)"
              >
                {{ Math.round((p.core_field_coverage?.[f.key] || 0) * 100) }}%
              </td>
              <td>
                <div style="display: flex; flex-wrap: wrap; gap: 3px; max-width: 220px">
                  <span v-for="dk in (p.detail_kinds || []).slice(0, 4)" :key="dk.kind" class="badge">{{ dk.kind }}</span>
                  <span v-if="!(p.detail_kinds || []).length" style="font-size: 11px; color: var(--fg-muted)">-</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="data?.caveats?.length" class="caveat-box">
        <ul>
          <li v-for="c in data.caveats" :key="c">{{ c }}</li>
        </ul>
      </div>
    </div>

    <ProvinceSchemaPanel v-if="inspectProvince" :initial-province="inspectProvince" />
  </div>
</template>
