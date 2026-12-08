import axios from 'axios'
export const api=axios.create({baseURL:import.meta.env.BASE_URL+'api'})
let csrf=localStorage.getItem('portal.csrf')||''
api.interceptors.request.use(c=>{if(csrf)c.headers['X-CSRF-Token']=csrf;return c})
export const setCsrf=(v:string)=>{csrf=v;localStorage.setItem('portal.csrf',v)}
export const PublicApi={issues:()=>api.get('/public/issues').then(r=>r.data),latest:()=>api.get('/public/issues/latest').then(r=>r.data),issue:(n:number)=>api.get(`/public/issues/${n}`).then(r=>r.data)}
export const AdminApi={
 login:(username:string,password:string)=>api.post('/admin/login',{username,password}).then(r=>{setCsrf(r.data.csrf_token);return r.data}),
 session:()=>api.get('/admin/session').then(r=>{setCsrf(r.data.csrf_token);return r.data}),logout:()=>api.post('/admin/logout'),
 issues:()=>api.get('/admin/issues').then(r=>r.data),issue:(n:number)=>api.get(`/admin/issues/${n}`).then(r=>r.data),runs:()=>api.get('/admin/imports').then(r=>r.data),
 importIssue:(d:any)=>api.post('/admin/imports',d).then(r=>r.data),importRun:(id:number)=>api.get(`/admin/imports/${id}`).then(r=>r.data),editIssue:(n:number,d:any)=>api.put(`/admin/issues/${n}`,d),category:(id:number,category:string)=>api.put(`/admin/items/${id}/category`,{category}),
 highlights:(n:number,item_ids:number[])=>api.put(`/admin/issues/${n}/highlights`,{item_ids}),publish:(n:number,force=false)=>api.post(`/admin/issues/${n}/publish`,null,{params:{force}}),pdf:(n:number)=>api.post(`/admin/issues/${n}/pdf`),
 categories:(n:number,categories:any[])=>api.put(`/admin/issues/${n}/categories`,{categories}).then(r=>r.data),
 dedupGroups:(n:number,offset=0,includeLow=false)=>api.get(`/admin/issues/${n}/dedup-groups`,{params:{offset,limit:20,include_low:includeLow}}).then(r=>r.data),
 confirmDedup:(id:number,kept_item_ids:number[],final_category:string)=>api.put(`/admin/dedup-groups/${id}`,{master_item_id:kept_item_ids[0],kept_item_ids,final_category}),
 restoreDedup:(id:number)=>api.post(`/admin/dedup-groups/${id}/restore`),
 rerunDedup:(n:number,mode:string)=>api.post(`/admin/issues/${n}/dedup-rerun`,null,{params:{mode}}).then(r=>r.data),
 createItem:(n:number,d:any)=>api.post(`/admin/issues/${n}/items`,d).then(r=>r.data),
 editItem:(id:number,d:any)=>api.put(`/admin/items/${id}`,d).then(r=>r.data),deleteItem:(id:number)=>api.delete(`/admin/items/${id}`),restoreItem:(id:number)=>api.post(`/admin/items/${id}/restore`),
 uploadAttachment:(id:number,file:File,onProgress?:(percent:number)=>void)=>{const data=new FormData();data.append('file',file);return api.post(`/admin/items/${id}/attachments`,data,{onUploadProgress:e=>onProgress?.(e.total?Math.round(e.loaded/e.total*100):0)}).then(r=>r.data)},
 editAttachment:(id:number,d:any)=>api.put(`/admin/attachments/${id}`,d),deleteAttachment:(id:number)=>api.delete(`/admin/attachments/${id}`)
 ,createDraft:(data:{issue_number:number;period_start:string;period_end:string;source_start:string;source_end:string})=>api.post('/admin/issues',data).then(r=>r.data)
 ,overview:(n:number)=>api.get(`/admin/issues/${n}/overview`).then(r=>r.data)
 ,generateOverview:(n:number)=>api.post(`/admin/issues/${n}/overview/generate`).then(r=>r.data)
 ,applyOverview:(n:number)=>api.post(`/admin/issues/${n}/overview/apply`).then(r=>r.data)
 ,wordPreview:(n:number,file:File)=>{const data=new FormData();data.append('file',file);return api.post(`/admin/issues/${n}/word-preview`,data).then(r=>r.data)}
 ,wordApply:(n:number,file:File,data:any)=>{const f=new FormData();f.append('file',file);f.append('payload',JSON.stringify(data));return api.post(`/admin/issues/${n}/word-apply-file`,f).then(r=>r.data)}
 ,pdfPreview:(n:number,file:File)=>{const data=new FormData();data.append('file',file);return api.post(`/admin/issues/${n}/pdf-preview`,data).then(r=>r.data)}
 ,pdfApply:(n:number,file:File,data:any)=>{const f=new FormData();f.append('file',file);f.append('payload',JSON.stringify(data));return api.post(`/admin/issues/${n}/pdf-apply-file`,f).then(r=>r.data)}
 ,wechatBatches:()=>api.get('/admin/wechat-batches').then(r=>r.data)
 ,wechatBatch:(id:number)=>api.get(`/admin/wechat-batches/${id}`).then(r=>r.data)
 ,createWechatBatch:(n:number,file:File,d:any)=>{const f=new FormData();f.append('file',file);for(const k of ['period_start','period_end','source_start','source_end'])f.append(k,d[k]);return api.post(`/admin/issues/${n}/wechat-batches`,f).then(r=>r.data)}
 ,startWechatBatch:(id:number)=>api.post(`/admin/wechat-batches/${id}/start`).then(r=>r.data)
 ,editWechatCandidate:(id:number,d:any)=>api.put(`/admin/wechat-candidates/${id}`,d).then(r=>r.data)
 ,retryWechatCandidate:(id:number)=>api.post(`/admin/wechat-candidates/${id}/retry`).then(r=>r.data)
 ,writeWechatFeishu:(id:number,candidate_ids:number[],runPostprocess=true)=>api.post(`/admin/wechat-batches/${id}/write-feishu`,{candidate_ids},{params:{run_postprocess:runPostprocess}}).then(r=>r.data)
 ,finalizeWechatFeishu:(id:number)=>api.post(`/admin/wechat-batches/${id}/finalize-feishu`).then(r=>r.data)
 ,embeddingStatus:()=>api.get('/admin/embeddings/status').then(r=>r.data)
 ,embeddingBackfill:(force=false,failed_only=false)=>api.post('/admin/embeddings/backfill',null,{params:{force,failed_only}}).then(r=>r.data)
 ,modelConfigs:()=>api.get('/admin/model-configs').then(r=>r.data)
 ,saveModelConfig:(slot:string,d:any)=>api.put(`/admin/model-configs/${slot}`,d).then(r=>r.data)
 ,testModelConfig:(slot:string,d:any)=>api.post(`/admin/model-configs/${slot}/test`,d).then(r=>r.data)
}

export const McpApi={
 selfServiceStatus:()=>api.get('/mcp/self-service/status').then(r=>r.data),
 selfServiceClaim:(d:{owner_name:string;passcode:string;note?:string})=>api.post('/mcp/self-service/claim',d).then(r=>r.data),
 adminOverview:()=>api.get('/admin/mcp/overview').then(r=>r.data),
 adminUpdateSettings:(d:any)=>api.put('/admin/mcp/settings',d).then(r=>r.data),
 adminCreateToken:(d:{owner_name:string;note?:string})=>api.post('/admin/mcp/tokens',d).then(r=>r.data),
 adminRevokeToken:(id:number)=>api.post(`/admin/mcp/tokens/${id}/revoke`).then(r=>r.data)
}
