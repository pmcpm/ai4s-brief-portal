<template>
  <div class="mcp-admin">
    <header class="topbar">
      <div class="brand">
        <span class="logo">AI</span>
        <span>MCP 密钥与审计管理</span>
      </div>
      <div class="download-actions">
        <router-link class="button light" to="/mcp-key">MCP 指南</router-link>
        <router-link class="button light" to="/admin">快报后台</router-link>
        <router-link class="button light" to="/admin/dataip">数据知识产权管理</router-link>
      </div>
    </header>

    <main class="admin-shell">
      <div v-if="!logged" class="panel">
        <h2>请先登录管理后台</h2>
        <p class="muted">请前往 <router-link to="/admin">快报管理后台</router-link> 完成管理员登录后刷新本页。</p>
      </div>

      <template v-else>
        <div v-if="notice" :class="['notice-banner', noticeType]">{{ notice }}</div>

        <section class="panel">
          <h2>自助领取与安全配置</h2>
          <div class="mcp-settings-grid">
            <label class="field">
              <span>自助领取开关</span>
              <select v-model="settingsForm.self_service_enabled">
                <option :value="true">开启（可凭口令自助领取）</option>
                <option :value="false">关闭（仅管理员手动签发）</option>
              </select>
            </label>
            <label class="field">
              <span>{{ settingsState.passcode_configured ? '修改领取口令（已配置）' : '设置领取口令（未配置）' }}</span>
              <input v-model="settingsForm.new_passcode" type="password" placeholder="留空不修改（至少4位）" />
            </label>
            <label class="field">
              <span>单 Token 限流（次/分钟）</span>
              <input v-model.number="settingsForm.rate_limit_per_min" type="number" min="5" max="600" />
            </label>
            <label class="field">
              <span>对外 MCP 地址</span>
              <input v-model.trim="settingsForm.public_endpoint_url" />
            </label>
          </div>
          <div class="action-row">
            <button class="button" :disabled="busy" @click="saveSettings">保存配置</button>
          </div>
        </section>

        <section class="panel">
          <h2>管理员手动签发密钥</h2>
          <div class="mcp-create-grid">
            <label class="field">
              <span>持有人姓名</span>
              <input v-model.trim="createForm.owner_name" placeholder="演示用户" />
            </label>
            <label class="field">
              <span>备注</span>
              <input v-model.trim="createForm.note" placeholder="演示用途" />
            </label>
            <div class="field">
              <span>&nbsp;</span>
              <button class="button" :disabled="busy || !createForm.owner_name" @click="createToken">签发新密钥</button>
            </div>
          </div>
          <div v-if="createdToken" class="created-box">
            <p><b>新签发密钥（{{ createdToken.owner_name }}，明文仅显示一次）：</b></p>
            <pre>{{ createdToken.token }}</pre>
            <button class="button light compact" @click="copy(createdToken.token)">复制 Token</button>
          </div>
        </section>

        <section class="panel">
          <div class="section-head">
            <h2>已发放密钥列表（{{ tokens.length }}）</h2>
            <button class="button light compact" @click="loadOverview">刷新</button>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>持有人</th>
                  <th>前缀</th>
                  <th>来源</th>
                  <th>状态</th>
                  <th>调用次数</th>
                  <th>最后使用</th>
                  <th>创建时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="t in tokens" :key="t.id">
                  <td>{{ t.id }}</td>
                  <td><b>{{ t.owner_name }}</b><div class="sub">{{ t.note }}</div></td>
                  <td><code>{{ t.token_prefix }}</code></td>
                  <td>{{ t.source === 'admin' ? '管理员签发' : '自助领取' }}</td>
                  <td><span :class="['status-pill', t.status === 'active' ? 'ok' : 'revoked']">{{ t.status === 'active' ? '有效' : '已吊销' }}</span></td>
                  <td>{{ t.call_count }}</td>
                  <td>{{ fmtTime(t.last_used_at) }}</td>
                  <td>{{ fmtTime(t.created_at) }}</td>
                  <td>
                    <button v-if="t.status === 'active'" class="button danger compact" :disabled="busy" @click="revoke(t)">吊销</button>
                    <span v-else class="muted">-</span>
                  </td>
                </tr>
                <tr v-if="!tokens.length">
                  <td colspan="9" class="muted">暂无已发放密钥</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel">
          <h2>最近调用审计日志（最多显示 100 条）</h2>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>持有人</th>
                  <th>方法 / 工具</th>
                  <th>状态</th>
                  <th>耗时</th>
                  <th>来源 IP</th>
                  <th>参数 / 错误</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="l in logs" :key="l.id">
                  <td>{{ fmtTime(l.created_at) }}</td>
                  <td>{{ l.owner_name || '-' }}</td>
                  <td><code>{{ l.tool_name || l.method }}</code></td>
                  <td><span :class="['status-pill', l.status === 'ok' ? 'ok' : 'revoked']">{{ l.status }}</span></td>
                  <td>{{ l.duration_ms }}ms</td>
                  <td>{{ l.client_ip }}</td>
                  <td class="mono-cell">{{ l.error_message || l.args_summary || '-' }}</td>
                </tr>
                <tr v-if="!logs.length">
                  <td colspan="7" class="muted">暂无调用日志</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </template>
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { AdminApi, McpApi } from '../api'

const logged = ref(false)
const busy = ref(false)
const notice = ref('')
const noticeType = ref<'ok' | 'err'>('ok')
const tokens = ref<any[]>([])
const logs = ref<any[]>([])
const createdToken = ref<any>(null)

const settingsState = reactive({
  passcode_configured: false,
})

const settingsForm = reactive({
  self_service_enabled: true,
  new_passcode: '',
  rate_limit_per_min: 60,
  public_endpoint_url: `${window.location.origin}${import.meta.env.BASE_URL}mcp`,
})

const createForm = reactive({
  owner_name: '',
  note: '',
})

function fmtTime(v: string | null) {
  if (!v) return '-'
  return v.replace('T', ' ').slice(0, 19)
}

function showNotice(msg: string, type: 'ok' | 'err' = 'ok') {
  notice.value = msg
  noticeType.value = type
}

async function copy(text: string) {
  let ok = false
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text)
      ok = true
    } catch {
      ok = false
    }
  }
  if (!ok) {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.setAttribute('readonly', '')
    ta.style.position = 'fixed'
    ta.style.top = '-9999px'
    ta.style.left = '-9999px'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.focus()
    ta.select()
    ta.setSelectionRange(0, text.length)
    try {
      ok = document.execCommand('copy')
    } catch {
      ok = false
    }
    document.body.removeChild(ta)
  }
  if (ok) {
    showNotice('已复制到剪贴板')
  } else {
    showNotice('复制失败，请手动复制', 'err')
  }
}

async function loadOverview() {
  try {
    await AdminApi.session()
    logged.value = true
    const data = await McpApi.adminOverview()
    settingsState.passcode_configured = !!data.settings.passcode_configured
    settingsForm.self_service_enabled = !!data.settings.self_service_enabled
    settingsForm.rate_limit_per_min = data.settings.rate_limit_per_min || 60
    settingsForm.public_endpoint_url = data.settings.public_endpoint_url || `${window.location.origin}${import.meta.env.BASE_URL}mcp`
    tokens.value = data.tokens || []
    logs.value = data.audit_logs || []
  } catch {
    logged.value = false
  }
}

async function saveSettings() {
  busy.value = true
  try {
    await McpApi.adminUpdateSettings({
      self_service_enabled: settingsForm.self_service_enabled,
      new_passcode: settingsForm.new_passcode || undefined,
      rate_limit_per_min: settingsForm.rate_limit_per_min,
      public_endpoint_url: settingsForm.public_endpoint_url,
    })
    settingsForm.new_passcode = ''
    showNotice('MCP 配置已保存')
    await loadOverview()
  } catch (e: any) {
    showNotice(e?.response?.data?.detail || '保存失败', 'err')
  } finally {
    busy.value = false
  }
}

async function createToken() {
  busy.value = true
  try {
    createdToken.value = await McpApi.adminCreateToken({
      owner_name: createForm.owner_name,
      note: createForm.note,
    })
    createForm.owner_name = ''
    createForm.note = ''
    showNotice('已签发新密钥')
    await loadOverview()
  } catch (e: any) {
    showNotice(e?.response?.data?.detail || '签发失败', 'err')
  } finally {
    busy.value = false
  }
}

async function revoke(t: any) {
  if (!confirm(`确认吊销 ${t.owner_name} (${t.token_prefix}) 的 MCP 密钥吗？吊销后立即失效。`)) return
  busy.value = true
  try {
    await McpApi.adminRevokeToken(t.id)
    showNotice(`已吊销 ${t.owner_name} 的密钥`)
    await loadOverview()
  } catch (e: any) {
    showNotice(e?.response?.data?.detail || '吊销失败', 'err')
  } finally {
    busy.value = false
  }
}

onMounted(loadOverview)
</script>

<style scoped>
.mcp-admin { min-height: 100vh; font-family: "Cascadia Code", "Cascadia Mono", "PingFang SC", "Microsoft YaHei", sans-serif; }
.mcp-admin code, .mcp-admin pre, .created-box pre, .mono-cell { font-family: "Cascadia Code", "Cascadia Mono", Consolas, monospace; }
.mcp-admin .download-actions a { text-decoration: none; }
.panel h2 { margin: 0 0 14px; font-size: 18px; color: #174c70; }
.mcp-settings-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; align-items: end; }
.mcp-create-grid { display: grid; grid-template-columns: 1fr 1fr auto; gap: 14px; align-items: end; }
.field { font-size: 13px; font-weight: 600; color: #174c70; }
.field input, .field select { font-weight: 400; background: #fff; height: 40px; }
.action-row { margin-top: 14px; display: flex; gap: 8px; }
.created-box { margin-top: 14px; padding: 14px; background: #f7fdf9; border: 1px solid #9ed9be; border-radius: 12px; }
.created-box pre { background: #163042; color: #eef5fa; padding: 10px 12px; border-radius: 8px; overflow-x: auto; font-size: 13px; }
.section-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.section-head h2 { margin: 0; }
.sub { font-size: 12px; color: #718697; }
.mono-cell { max-width: 280px; word-break: break-all; font-size: 12px; color: #526f82; }
.status-pill { display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; }
.status-pill.ok { background: #e8f5ef; color: #27805f; }
.status-pill.revoked { background: #fdeaea; color: #a33; }
.notice-banner { padding: 11px 16px; border-radius: 12px; font-size: 13.5px; margin-bottom: 16px; font-weight: 600; }
.notice-banner.ok { background: #e8f5ef; color: #27805f; border: 1px solid #b6e0cc; }
.notice-banner.err { background: #fdeaea; color: #a33; border: 1px solid #f2bcbc; }
.button.compact { padding: 6px 11px; font-size: 12px; border-radius: 8px; }
@media (max-width: 960px) {
  .mcp-settings-grid, .mcp-create-grid { grid-template-columns: 1fr; }
}
</style>
