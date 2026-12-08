<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { ProvinceOverview } from '@/lib/types';
import { callServerTool, hostState } from '@/lib/mcpBridge';

const props = defineProps<{
  initialPayload?: Record<string, any> | null;
  provinces?: ProvinceOverview[];
  initialProvince?: string;
}>();

const selectedProvince = ref(props.initialProvince || props.initialPayload?.province_code || '');
const search = ref('');
const loading = ref(false);
const data = ref<Record<string, any> | null>(props.initialPayload || null);

async function loadProvince(code: string): Promise<void> {
  if (!code || !hostState.canCallTools) return;
  selectedProvince.value = code;
  loading.value = true;
  try {
    data.value = await callServerTool('get_province_schema', { province: code });
  } finally {
    loading.value = false;
  }
}

watch(
  () => props.initialPayload,
  (v) => {
    if (v) {
      data.value = v;
      if (v.province_code) selectedProvince.value = v.province_code;
    }
  },
);

watch(
  () => props.initialProvince,
  (code) => {
    if (code && code !== selectedProvince.value) loadProvince(code);
  },
);

const fields = computed<any[]>(() => {
  const raw = Array.isArray(data.value?.fields) ? data.value!.fields : [];
  const q = search.value.trim().toLowerCase();
  if (!q) return raw;
  return raw.filter((item) => JSON.stringify(item).toLowerCase().includes(q));
});

const isDictMode = computed(() => {
  const first = fields.value[0];
  return first && first.sample_coverage === undefined;
});

const dictColumns = computed(() => {
  const first = fields.value[0];
  return first ? Object.keys(first).slice(0, 6) : [];
});
</script>

<template>
  <div class="card">
    <div class="card-header">
      <div>
        <h3 class="card-title">{{ data?.province_name || '省市' }}字段规范清单</h3>
        <p class="card-subtitle">{{ data?.schema_source || '选择省市查看官方字段字典或实存抽样覆盖率' }}</p>
      </div>
      <div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap">
        <select v-if="provinces?.length" v-model="selectedProvince" class="select" @change="loadProvince(selectedProvince)">
          <option value="" disabled>选择省市</option>
          <option v-for="p in provinces" :key="p.code" :value="p.code">{{ p.name }}</option>
        </select>
        <input v-model="search" class="input" style="width: 170px" placeholder="筛选字段名/含义…" />
      </div>
    </div>

    <div v-if="data?.detail_kinds?.length" style="display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px">
      <span v-for="dk in data.detail_kinds" :key="dk.kind" class="badge badge-accent">
        关联明细（{{ dk.kind }}）：{{ dk.count.toLocaleString() }}
      </span>
    </div>

    <div v-if="loading" class="empty-state"><span class="loading-bar"><span class="dot-pulse" /> 加载字段字典…</span></div>
    <div v-else class="table-wrap" style="max-height: 460px; overflow-y: auto">
      <table v-if="!isDictMode" class="data-table">
        <thead>
          <tr>
            <th>实存字段名</th>
            <th class="text-right" style="width: 110px">抽样非空数</th>
            <th style="width: 180px">抽样覆盖率</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in fields" :key="f.field">
            <td class="mono" style="font-size: 11.5px">{{ f.field }}</td>
            <td class="text-right num">{{ f.non_empty_in_sample }}</td>
            <td>
              <div style="display: flex; align-items: center; gap: 8px">
                <div class="bar-track"><div class="bar-fill" :style="{ width: `${Math.round((f.sample_coverage || 0) * 100)}%` }" /></div>
                <span class="num" style="width: 44px; text-align: right; font-size: 11.5px">{{ Math.round((f.sample_coverage || 0) * 100) }}%</span>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <table v-else class="data-table">
        <thead>
          <tr>
            <th v-for="col in dictColumns" :key="col">{{ col }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(f, idx) in fields" :key="idx">
            <td v-for="col in dictColumns" :key="col" style="font-size: 12px; word-break: break-word">{{ f[col] ?? '-' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
