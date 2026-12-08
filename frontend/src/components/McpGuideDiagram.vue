<template>
  <figure class="guide-example">
    <figcaption>{{ title }} <small>示意</small></figcaption>
    <dl>
      <div v-for="step in steps" :key="step.label">
        <dt>{{ step.label }}</dt>
        <dd>{{ step.value }}</dd>
      </div>
    </dl>
  </figure>
</template>

<script setup lang="ts">
defineProps<{
  title: string
  steps: { label: string; value: string }[]
}>()
</script>

<style scoped>
.guide-example {
  margin: 12px 0 22px;
  border: 1px solid #cbe0ec;
  border-radius: 10px;
  background: #f6fafc;
  padding: 14px;
  color: #183247;
}
figcaption, dt { font-weight: 650; }
small { color: #48667b; margin-left: 6px; font-weight: 400; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(165px, 100%), 1fr)); gap: 8px; margin: 12px 0 0; }
dl div { padding: 9px 10px; background: white; border: 1px solid #dde9f0; border-radius: 6px; }
dt { font-size: 13px; }
dd { margin: 4px 0 0; font-size: 13px; overflow-wrap: anywhere; }
</style>
