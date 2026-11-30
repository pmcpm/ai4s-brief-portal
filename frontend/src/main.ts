import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import PublicView from './views/PublicView.vue'
import AdminView from './views/AdminView.vue'
import DataIPView from './views/DataIPView.vue'
import DataIPAdminView from './views/DataIPAdminView.vue'
import './style.css'
import './public.css'

const router = createRouter({history:createWebHistory(),routes:[
  {path:'/',component:PublicView},
  {path:'/issues/:number',component:PublicView},
  {path:'/admin',component:AdminView},
  {path:'/data-ip',component:DataIPView},
  {path:'/admin/dataip',component:DataIPAdminView}
]})
createApp(App).use(router).mount('#app')
