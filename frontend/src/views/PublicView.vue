<template>
  <header class="topbar">
    <div class="brand"><span class="logo">AI</span><span>AI4Science技术动向监测</span></div>
    <div class="download-actions">
      <router-link class="button nav-primary" to="/data-ip">数据知识产权</router-link>
      <router-link class="button nav-primary" to="/mcp-key">MCP</router-link>
      <a v-if="data?.source_document_url && data.number !== 24" class="button light" :href="data.source_document_url">下载原 DOCX</a>
      <a v-if="data?.pdf_url" class="button light" :href="publicUrl(data.pdf_url)">下载 PDF</a>
    </div>
  </header>
  <div v-if="loading" class="loading">正在加载快报…</div>
  <div v-else-if="error" class="loading error">{{ error }}</div>
  <div v-else class="shell">
    <aside class="side">
      <div class="muted issue-label">选择期次</div>
      <div ref="picker" class="issue-picker">
        <button class="issue-select" type="button" :aria-expanded="pickerOpen" @click="pickerOpen = !pickerOpen">
          <span>第 {{ data.number }} 期</span><span class="select-chevron" :class="{ open: pickerOpen }"></span>
        </button>
        <div v-if="pickerOpen" class="issue-menu">
          <button v-for="issue in issues" :key="issue.number" type="button" :class="{ selected: issue.number === data.number }" @click="changeIssue(issue.number)">
            <span>第 {{ issue.number }} 期</span><span v-if="issue.number === data.number" class="selected-mark">✓</span>
          </button>
        </div>
      </div>
      <nav class="nav">
        <a href="#contents" :class="{ active: activeSection === 'contents' }"><span>本期要目</span></a>
        <a href="#overview" :class="{ active: activeSection === 'overview' }"><span>{{ data.number >= 26 ? 'AI4Science技术动向概述' : '动向概述' }}</span></a>
        <a v-for="(category, index) in categories" :key="category" :href="`#section-${index}`"
           :class="{ active: activeSection === `section-${index}` }">
          <span>{{ sectionNumber(index + 1) }} {{ category }}</span><b>{{ data.counts[category] || 0 }}</b>
        </a>
        <a href="#product" :class="{ active: activeSection === 'product' }">
          <span>产品简介</span>
        </a>
      </nav>
    </aside>
    <main>
      <section class="hero">
        <h1>AI4Science技术动向简报（第{{ data.number }}期）</h1>
        <p class="muted">{{ data.display_date_text || `${data.period_start} — ${data.period_end}` }}</p>
        <div class="metrics">
          <div class="metric"><div class="muted">动态收录</div><b>{{ data.total }}</b> 条</div>
          <div class="metric"><div class="muted">内容栏目</div><b>{{ categories.length }}</b> 个</div>
        </div>
      </section>
      <section id="contents" class="section observed-section">
        <h2>本期要目</h2>
        <div class="highlights">
          <button v-for="item in data.highlights" :key="item.id" class="highlight" @click="jumpToItem(item.id)">
            <span class="tag">{{ item.category }}</span><span class="highlight-title">{{ item.title }}</span>
          </button>
          <p v-if="!data.highlights.length" class="muted">本期暂未设置要目。</p>
        </div>
      </section>
      <section id="overview" class="section observed-section">
        <h2>{{ data.number >= 26 ? 'AI4Science技术动向概述' : '动向概述' }}</h2><div class="body-text overview-text"><p v-for="(paragraph, index) in overviewParagraphs" :key="index">{{ paragraph }}</p></div>
      </section>
      <section v-for="(category, index) in categories" :id="`section-${index}`" :key="category" class="section observed-section">
        <h2>{{ category }} <span class="tag">{{ data.counts[category] || 0 }}</span></h2>
        <div class="cards">
          <article v-for="item in data.categories[category]" :id="`item-${item.id}`" :key="item.id" class="card" :class="{ targeted: targetedItem === item.id }">
            <span class="tag">{{ category }}</span><h3>{{ item.title }}</h3><div class="body-text item-body"><p v-for="(paragraph,pIndex) in bodyParagraphs(item)" :key="pIndex">{{ paragraph }}</p></div>
            <figure v-for="attachment in imageAttachments(item)" :key="attachment.id">
              <img :src="attachmentUrl(attachment.url)" :alt="figureCaption(item, attachment) || attachment.filename" loading="lazy" decoding="async"><figcaption v-if="figureCaption(item, attachment)">{{ figureCaption(item, attachment) }}</figcaption>
            </figure>
            <div class="meta">
              <div v-if="item.source_name && !splitSourceUrls(item.source_name).length">来源：{{ item.source_name }}</div>
              <div v-if="splitSourceUrls(item.source_url || item.source_name).length" data-source-native>
                <div v-if="splitSourceUrls(item.source_url || item.source_name).length > 1" class="source-links"><span>链接：</span><ul><li v-for="url in splitSourceUrls(item.source_url || item.source_name)" :key="url"><a :href="url" target="_blank" rel="noopener noreferrer">{{ url }}</a></li></ul></div>
                <div v-else>链接：<a :href="splitSourceUrls(item.source_url || item.source_name)[0]" target="_blank" rel="noopener noreferrer">{{ splitSourceUrls(item.source_url || item.source_name)[0] }}</a></div>
              </div>
              <div v-if="item.contributor">供稿人：{{ item.contributor }}</div><div v-if="item.patent_number">专利号：{{ item.patent_number }}</div>
              <div v-if="item.paper_venue">论文来源：{{ item.paper_venue }}</div>
              <div v-for="attachment in fileAttachments(item)" :key="attachment.id"><a :href="attachmentUrl(attachment.url)">附件：{{ attachment.filename }}</a></div>
            </div>
          </article>
          <p v-if="!data.categories[category]?.length" class="muted">本期暂无相关记录。</p>
        </div>
      </section>
      <footer id="product" class="footer observed-section">
        <h2>产品简介</h2><p class="body-text">{{ data.product_intro || defaultIntro }}</p>
        <h2>产品声明</h2><p class="body-text">{{ data.product_statement || defaultStatement }}</p>
        <div class="footer-grid"><div v-for="(contact, index) in data.editorial_contacts" :key="`${contact.name}-${index}`"><b v-if="index === 0">编辑部</b><p>联系人：{{ contact.name }}<br>{{ contact.organization }}<br>联系电话：{{ contact.phone }}</p></div></div>
      </footer>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { PublicApi } from '../api'
import { splitSourceUrls } from '../sourceUrls'

const route = useRoute(), router = useRouter(), issues = ref<any[]>([]), data = ref<any>(null)
const loading = ref(true), error = ref(''), activeSection = ref('contents'), targetedItem = ref<number | null>(null)
const pickerOpen = ref(false), picker = ref<HTMLElement | null>(null)
let targetTimer: number | undefined
const categories = computed<string[]>(() => data.value?.category_order || Object.keys(data.value?.categories || {}))
const overviewParagraphs = computed(() => (data.value?.overview || '本期概述待补充。').split(/\n+/).map((value:string)=>value.trim()).filter(Boolean))
const contentParagraphs = (value:string) => (value || '').split(/\n+/).map(text=>text.trim()).filter(Boolean)
const defaultIntro = '《AI4Science技术动向简报》面向AI4Science领域，开展相关信息扫描、跟踪和监测。'
const defaultStatement = '所刊载文字、图片均编辑自公开信息，仅用于信息传递。'
const sectionNumber = (value: number) => String(value).padStart(2, '0')
const imageAttachments = (item: any) => item.attachments.filter((x: any) => x.mime_type.startsWith('image/'))
const fileAttachments = (item: any) => item.attachments.filter((x: any) => !x.mime_type.startsWith('image/'))
const attachmentUrl = (url: string) => url.startsWith('/api/public/attachments/') ? import.meta.env.BASE_URL.replace(/\/$/, '') + url : url
const publicUrl = (url: string) => url.startsWith('/api/public/') ? import.meta.env.BASE_URL.replace(/\/$/, '') + url : url
function inlineFigureCaption(item: any): string {
  const images = imageAttachments(item), parts = contentParagraphs(item.content), last = parts[parts.length - 1] || ''
  return images.length === 1 && !images[0].caption && /^\u56fe(?:\s+|\d)/.test(last) ? last : ''
}
function bodyParagraphs(item: any): string[] {
  const parts = contentParagraphs(item.content)
  return inlineFigureCaption(item) ? parts.slice(0, -1) : parts
}
function figureCaption(item: any, attachment: any): string {
  const caption = attachment.caption || inlineFigureCaption(item)
  if (!caption || attachment.caption || /^\u56fe\s*\d/.test(caption)) return caption
  const allImages = categories.value.flatMap(category => (data.value?.categories?.[category] || []).flatMap(imageAttachments))
  const index = allImages.findIndex((image: any) => image.id === attachment.id)
  return index < 0 ? caption : caption.replace(/^\u56fe\s+/, '\u56fe' + (index + 1) + ' ')
}
function updateActiveSection() { const sections=Array.from(document.querySelectorAll<HTMLElement>('.observed-section')); const anchor=window.scrollY+150; let current=sections[0]; for(const section of sections){if(section.offsetTop<=anchor)current=section;else break} if(window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-10)current=sections[sections.length-1]; if(current)activeSection.value=current.id }
function setupScrollTracking() { window.removeEventListener('scroll',updateActiveSection); window.addEventListener('scroll',updateActiveSection,{passive:true}); updateActiveSection() }
async function load() { loading.value=true; error.value=''; try { issues.value=(await PublicApi.issues()).items; const number=Number(route.params.number)||issues.value[0]?.number; if(!number) throw new Error('暂无已发布快报'); data.value=await PublicApi.issue(number); await nextTick(); setupScrollTracking() } catch(reason:any) { error.value=reason.response?.data?.detail||reason.message } finally { loading.value=false } }
function changeIssue(number:number){pickerOpen.value=false;router.push(`/issues/${number}`)}
function closePicker(event:MouseEvent){if(picker.value&&!picker.value.contains(event.target as Node))pickerOpen.value=false}
function jumpToItem(id:number){const element=document.getElementById(`item-${id}`);if(!element)return;targetedItem.value=id;element.scrollIntoView({behavior:'smooth',block:'center'});window.clearTimeout(targetTimer);targetTimer=window.setTimeout(()=>targetedItem.value=null,2200)}
watch(()=>route.params.number,load);onMounted(()=>{load();document.addEventListener('click',closePicker)});onBeforeUnmount(()=>{window.removeEventListener('scroll',updateActiveSection);document.removeEventListener('click',closePicker);window.clearTimeout(targetTimer)})
</script>
<style scoped>
.source-links{display:flex;align-items:flex-start}.source-links>span{flex-shrink:0}.source-links ul{margin:0;padding-left:1.25em;min-width:0;overflow-wrap:anywhere;list-style-type:disc}
</style>
