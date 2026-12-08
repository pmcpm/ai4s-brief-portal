import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import PublicView from './views/PublicView.vue'
import AdminView from './views/AdminView.vue'
import DataIPView from './views/DataIPView.vue'
import DataIPAdminView from './views/DataIPAdminView.vue'
import McpKeyView from './views/McpKeyView.vue'
import McpAdminView from './views/McpAdminView.vue'
import './style.css'
import './public.css'

const router = createRouter({history:createWebHistory(import.meta.env.BASE_URL),routes:[
  {path:'/',component:PublicView},
  {path:'/issues/:number',component:PublicView},
  {path:'/admin',component:AdminView},
  {path:'/data-ip',component:DataIPView},
  {path:'/admin/dataip',component:DataIPAdminView},
  {path:'/mcp-key',component:McpKeyView},
  {path:'/admin/mcp',component:McpAdminView}
]})
createApp(App).use(router).mount('#app')
