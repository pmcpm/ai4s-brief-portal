<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import type { ECharts } from 'echarts/core';
import { echarts } from '@/lib/echarts';
import { hostState } from '@/lib/mcpBridge';

const props = defineProps<{
  option: Record<string, any>;
  height?: string;
}>();

const emit = defineEmits<{
  (e: 'chart-click', params: any): void;
}>();

const elRef = ref<HTMLDivElement | null>(null);
let chart: ECharts | null = null;
let ro: ResizeObserver | null = null;

function renderChart(): void {
  if (!elRef.value) return;
  if (!chart) {
    chart = echarts.init(elRef.value, undefined, { renderer: 'canvas' });
    chart?.on('click', (params: any) => emit('chart-click', params));
  }
  if (chart && props.option && Object.keys(props.option).length > 0) {
    chart.setOption(props.option, true);
  }
}

onMounted(() => {
  renderChart();
  if (elRef.value && typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(() => {
      chart?.resize();
    });
    ro.observe(elRef.value);
  }
});

watch(
  () => [props.option, hostState.theme],
  () => {
    renderChart();
  },
  { deep: true },
);

onBeforeUnmount(() => {
  ro?.disconnect();
  chart?.dispose();
  chart = null;
});
</script>

<template>
  <div ref="elRef" :style="{ width: '100%', height: height || '340px' }" />
</template>
