<template>
  <header class="topbar"><div class="brand"><span class="logo">管</span><span>数据知识产权管理</span></div><div><router-link class="button light" to="/data-ip">公开展示</router-link> <router-link class="button light" to="/admin">快报管理</router-link></div></header>
  <main class="registry-admin"><section class="panel"><h1>地区接入状态</h1><p class="muted">各地区单独统计；首次导入及采集适配尚待核验。</p><p v-if="error" class="error">{{error}}</p><div class="sources"><article v-for="s in sources" :key="s.code"><b>{{s.name}}</b><p>{{s.enabled?'已启用':'尚未导入'}} · {{s.collector_ready?'采集可用':'采集未就绪'}}</p><small>最近成功采集：{{s.last_success_at||'无'}}</small></article></div></section><section class="panel"><h2>任务记录</h2><p v-if="!runs.length" class="muted">暂无任务记录。</p><div v-for="r in runs" :key="r.id">{{r.started_at}} · 来源 {{r.source_id}} · {{r.operation}} · {{r.status}} · 读取 {{r.records_seen}} · 新增 {{r.inserted}} · 更新 {{r.updated}} · 失败 {{r.failed}} <span class="error">{{r.error}}</span></div></section></main>
</template>
<script setup lang="ts">
import {ref,onMounted} from 'vue';import axios from 'axios';
const sources=ref<any[]>([]),runs=ref<any[]>([]),error=ref('');
onMounted(async()=>{try{const [a,b]=await Promise.all([axios.get('/api/admin/dataip/sources'),axios.get('/api/admin/dataip/runs')]);sources.value=a.data.items;runs.value=b.data.items}catch(e:any){error.value=e.response?.status===401?'请先在快报管理后台登录':'加载失败'}})
</script>
<style scoped>.registry-admin{max-width:1300px;margin:auto;padding:24px;display:grid;gap:16px}.sources{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.sources article{padding:14px;border:1px solid #dbe7ef;border-radius:12px}.sources p{margin:8px 0}</style>
