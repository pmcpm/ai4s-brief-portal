<template>
  <div class="mcp-page">
    <header class="topbar">
      <div class="brand">
        <span class="logo">AI</span>
        <span>AI4S技术动向与数据知识产权MCP指南</span>
      </div>
      <div class="download-actions">
        <router-link class="button light" to="/">快报展示</router-link>
        <router-link class="button light" to="/data-ip">数据知识产权</router-link>
      </div>
    </header>

    <div class="shell mcp-shell" data-directory-title="页面导航">
      <aside class="side">
        <div class="muted side-title">页面导航</div>
        <nav class="nav">
          <a
            v-for="item in topNavItems"
            :key="item.id"
            :href="`#${item.id}`"
            :class="{ active: activeSection === item.id }"
            @click.prevent="scrollToSection(item.id)"
          >
            <span>{{ item.label }}</span>
          </a>
          <div class="mcp-subnav">
            <a
              v-for="item in guideSubNavItems"
              :key="item.id"
              :href="`#${item.id}`"
              :class="{ active: activeSection === item.id }"
              @click.prevent="scrollToSection(item.id)"
            >
              <span>↳ {{ item.label }}</span>
            </a>
          </div>
        </nav>
      </aside>

      <main class="mcp-main">
        <section id="mcp-intro" class="panel mcp-hero">
          <h1>MCP接入说明</h1>
          <p class="mcp-intro">
            <b>什么是 MCP？</b>MCP（Model Context Protocol，模型上下文协议）是连接大模型客户端与外部数据源的标准化接口。完成一次配置后，大模型即可在对话中自动调用本平台工具，直接查询、统计与分析最新数据，无需手动导出或编写脚本。
          </p>
          <p class="muted">
            接入后可在 <b>Codex</b>、<b>Claude Code</b>、<b>Antigravity</b>、<b>WorkBuddy</b>、<b>DeepSeek Harness</b>
            等客户端中直接用自然语言访问<b>数据知识产权登记库</b>与<b>已发布 AI4S 快报库</b>。
          </p>
          <div class="endpoint-pill">
            <span>MCP 服务地址：</span>
            <code>{{ endpointUrl }}</code>
          </div>
        </section>

        <section v-if="!statusLoaded" id="mcp-claim" class="panel">
          <p class="muted">正在检查自助领取状态…</p>
        </section>

        <section v-else-if="!selfServiceEnabled" id="mcp-claim" class="panel warn-box">
          <h2>自助领取当前未开放</h2>
          <p v-if="!passcodeConfigured" class="muted">
            管理员尚未在后台设置领取口令，请联系管理员配置后再试。
          </p>
          <p v-else class="muted">
            管理员当前已暂停自助领取，如需个人密钥请联系管理员在后台手动签发。
          </p>
        </section>

        <section v-else id="mcp-claim" class="panel">
          <h2>领取个人 MCP 密钥</h2>
          <p class="muted">一人一 Key，永久有效（直至管理员吊销）。请妥善保管，勿分享给外部人员。</p>
          <form class="mcp-form" @submit.prevent="claim">
            <label class="field">
              <span>姓名（必填）</span>
              <input v-model.trim="form.owner_name" maxlength="64" placeholder="例如：张三" required />
            </label>
            <label class="field">
              <span>备注 / 使用设备（选填）</span>
              <input v-model.trim="form.note" maxlength="200" placeholder="例如：办公室电脑 / 博士生" />
            </label>
            <label class="field">
              <span>领取口令（必填）</span>
              <input v-model="form.passcode" type="password" maxlength="128" placeholder="请输入管理员提供的领取口令" required />
            </label>
            <p v-if="errorMsg" class="error full-span">{{ errorMsg }}</p>
            <div class="action-row full-span">
              <button class="button" type="submit" :disabled="busy">
                {{ busy ? '生成中…' : '验证口令并生成专属 Key' }}
              </button>
            </div>
          </form>
        </section>

        <section v-if="claimed" class="panel result-panel">
          <div class="section-head">
            <h2>已生成专属 MCP 密钥（明文仅展示这一次，请立即保存）</h2>
            <button class="button light" @click="copyText(claimed.token, 'token')">
              {{ copiedKey === 'token' ? '已复制 Token' : '复制 Token' }}
            </button>
          </div>
          <pre class="token-box">{{ claimed.token }}</pre>

          <div class="tab-bar">
            <button :class="['tab-btn', activeTab === 'codex' && 'active']" @click="activeTab = 'codex'">
              Codex
            </button>
            <button :class="['tab-btn', activeTab === 'cc' && 'active']" @click="activeTab = 'cc'">
              Claude Code
            </button>
            <button :class="['tab-btn', activeTab === 'agy' && 'active']" @click="activeTab = 'agy'">
              Antigravity
            </button>
            <button :class="['tab-btn', activeTab === 'workbuddy' && 'active']" @click="activeTab = 'workbuddy'">
              WorkBuddy
            </button>
            <button :class="['tab-btn', activeTab === 'dsh' && 'active']" @click="activeTab = 'dsh'">
              DeepSeek Harness
            </button>
          </div>

          <div v-if="activeTab === 'codex'" class="snippet-box">
            <div class="snippet-head">
              <span>写入 <code>~/.codex/config.toml</code>（或参考下方 Codex 图形界面配置指南）：</span>
              <button class="button light compact" @click="copyText(codexToml, 'codex')">
                {{ copiedKey === 'codex' ? '已复制' : '一键复制' }}
              </button>
            </div>
            <pre>{{ codexToml }}</pre>
          </div>

          <div v-if="activeTab === 'cc'" class="snippet-box">
            <div class="snippet-head">
              <span>在终端运行一条命令即可添加：</span>
              <button class="button light compact" @click="copyText(ccCommand, 'cc')">
                {{ copiedKey === 'cc' ? '已复制' : '一键复制' }}
              </button>
            </div>
            <pre>{{ ccCommand }}</pre>
          </div>

          <div v-if="activeTab === 'agy'" class="snippet-box">
            <div class="snippet-head">
              <span>写入 <code>~/.gemini/config/mcp_config.json</code>（详见下方 Antigravity 配置指南）：</span>
              <button class="button light compact" @click="copyText(jsonSnippet, 'agy')">
                {{ copiedKey === 'agy' ? '已复制' : '一键复制' }}
              </button>
            </div>
            <pre>{{ jsonSnippet }}</pre>
          </div>

          <div v-if="activeTab === 'workbuddy'" class="snippet-box">
            <div class="snippet-head">
              <span>WorkBuddy MCP JSON 配置（粘贴至 WorkBuddy 的 MCP 配置中）：</span>
              <button class="button light compact" @click="copyText(workbuddyJson, 'workbuddy')">
                {{ copiedKey === 'workbuddy' ? '已复制' : '一键复制' }}
              </button>
            </div>
            <pre>{{ workbuddyJson }}</pre>
          </div>

          <div v-if="activeTab === 'dsh'" class="snippet-box">
            <div class="snippet-head">
              <span>DeepSeek Harness YAML 配置（或参考下方图形界面配置指南）：</span>
              <button class="button light compact" @click="copyText(dshYaml, 'dsh')">
                {{ copiedKey === 'dsh' ? '已复制' : '一键复制' }}
              </button>
            </div>
            <pre>{{ dshYaml }}</pre>
          </div>
        </section>

        <section id="mcp-capabilities" class="panel">
          <h2>内置能力一览</h2>
          <div class="cap-grid">
            <div class="cap-card">
              <h3>数据知识产权（5 个工具）</h3>
              <ul>
                <li><code>dataip_overview</code>：各地区总量与最早/最新发布日期</li>
                <li><code>search_dataip_records</code>：按省/关键词/主体/行业/日期检索</li>
                <li><code>get_dataip_record_detail</code>：单条脱敏详情与关联明细</li>
                <li><code>aggregate_dataip_stats</code>：按省/月/行业/主体多维统计</li>
                <li><code>get_province_schema</code>：查询各省字段字典</li>
              </ul>
            </div>
            <div class="cap-card">
              <h3>AI4S 快报库（4 个工具）</h3>
              <ul>
                <li><code>list_brief_issues</code>：已发布期次列表</li>
                <li><code>get_issue_overview</code>：获取既有“概述”章节与重点条目</li>
                <li><code>search_brief_items</code>：按期次/分类/机构/关键词检索</li>
                <li><code>semantic_search_briefs</code>：512 维向量语义检索</li>
              </ul>
            </div>
            <div class="cap-card">
              <h3>其他</h3>
              <ul>
                <li><code>run_readonly_sql</code>：受控 SQL 查询（白名单表 + LIMIT≤200）</li>
                <li>Resources：各地区口径字典、白名单表与分类清单</li>
                <li>Prompts：省际对比分析、单期综述、跨期领域综述</li>
              </ul>
            </div>
          </div>
        </section>

        <section id="mcp-guide" class="panel">
          <h2>配置指南与示例</h2>

          <div id="mcp-example" class="guide-block">
            <h3>使用示例（以 Codex 为例）</h3>
            <p class="muted">
              完成接入后，无需手动编写脚本或导出表格，即可在对话中直接调用本平台 MCP 进行自然语言查询，并联动交互式可视化工作台。除下方演示的问答与调研篮闭环外，工作台还内置了<b>地理分布（登记地理分布）</b>、<b>数量趋势（多省时间趋势）</b>、<b>省市 × 行业矩阵</b>、<b>优势主体画像</b>、<b>地区字段规范</b>、<b>AI4S 快报语义检索</b>与<b>受控 SQL 查询编辑器</b>等功能。
            </p>

            <h4 class="guide-subhead">示例 1：问答中调用 MCP 与内联工具页面</h4>
            <p class="guide-desc">
              在对话框输入自然语言问题后，Agent 会自动调用 MCP 完成实时聚合统计并生成结论；点击消息上方的 <code>显示 Ai4s Brief</code> / <code>隐藏 Ai4s Brief</code> 可随时展开或收起内联 MCP 工具页，直接查看 Agent 执行的 SQL 语句与原始结果表，并支持结果内过滤、<code>导出 CSV</code> 与 <code>复制 MD</code>。
            </p>
            <McpGuideDiagram v-bind="guideExamples.example1" />

            <h4 class="guide-subhead">示例 2：侧边栏展开 MCP 工作台详情页</h4>
            <p class="guide-desc">
              点击内联卡片的展开按钮，即可在侧边栏全屏打开「AI4S 数据知识产权与快报工作台」，实现左侧对话、右侧可视化探索的双栏联动——支持自由切换<b>全国地图与总览（地理分布）</b>、<b>多省时间趋势（数量趋势）</b>、<b>省市 × 行业矩阵</b>、<b>头部主体画像（优势主体）</b>、<b>地区字段规范</b>、<b>记录检索与明细</b>，以及 <b>AI4S 快报语义检索</b>与 <b>SQL 查询</b>。
            </p>
            <McpGuideDiagram v-bind="guideExamples.example2" />

            <h4 class="guide-subhead">示例 3：收藏感兴趣条目并挂载到下轮对话上下文</h4>
            <p class="guide-desc">
              在工作台中浏览数据知识产权记录或 AI4S 快报时，可将关注的条目一键收藏至右上角 <code>调研篮</code>；勾选目标条目后点击 <code>挂载到下轮对话</code>，所选条目的结构化摘要会自动作为上下文挂载到输入框，方便你在下一轮对话中围绕指定条目精准追问。
            </p>
            <McpGuideDiagram v-bind="guideExamples.example3" />

            <h4 class="guide-subhead">示例 4：一键让 Agent 基于所选条目生成对比报告或综述</h4>
            <p class="guide-desc">
              在调研篮中勾选关注的记录后，也可直接点击 <code>一键让 Agent 对比 DataIP</code> 或 <code>一键让 Agent 撰写快报综述</code>，自动拼装包含全部所选记录明细的分析指令并发送给 Agent，快速输出结构化的对比分析报告或领域综述。
            </p>
            <McpGuideDiagram v-bind="guideExamples.example4" />
          </div>

          <div id="guide-codex" class="guide-block">
            <h3>Codex 配置指南</h3>
            <ol class="guide-steps">
              <li>打开 Codex <b>设置</b>，在左侧「集成」栏中点击 <code>插件</code>。</li>
              <li>点击右上角 <code>添加</code> 按钮，在下拉菜单中选择 <code>添加 MCP 服务器</code>。</li>
              <li>在「连接至自定义 MCP」表单中按以下说明填写：
                <ul class="guide-sublist">
                  <li><b>名称</b>：填写便于辨别的自定义名称，例如 <code>ai4s_brief</code>。</li>
                  <li><b>类型</b>：点击切换为 <code>流式 HTTP</code>。</li>
                  <li><b>URL</b>：填入本页顶部展示的服务地址 <code>{{ endpointUrl }}</code>。</li>
                  <li><b>Bearer 令牌环境变量</b>：<b>留空不填</b>（请勿直接把 Key 粘贴到此处）。</li>
                  <li><b>标头</b>：左侧「键」填写 <code>Authorization</code>，右侧「值」填写 <code>Bearer &lt;你在本页领取的个人Key&gt;</code>（注意 <code>Bearer</code> 后有一个英文空格）。</li>
                  <li><b>来自环境变量的标头</b>：<b>留空不填</b>。</li>
                </ul>
              </li>
              <li>点击右下角 <code>保存</code> 即可完成接入，随后在对话框中直接提问即可调用。</li>
            </ol>
            <McpGuideDiagram v-bind="guideExamples.codex" />
          </div>

          <div id="guide-cc" class="guide-block">
            <h3>Claude Code 配置指南</h3>
            <ol class="guide-steps">
              <li>在本页上方领取个人 MCP 密钥，切换到 <code>Claude Code</code> 标签页并点击 <code>一键复制</code> 获取添加命令。</li>
              <li>打开 Claude Code（或系统终端），将复制的 <code>claude mcp add --transport http ai4s-dataip ...</code> 命令直接粘贴并回车执行（若提示命令执行确认，选择 <code>Yes</code> 或 <code>Yes, and don't ask again</code> 放行）。</li>
              <li>看到返回 <code>Added HTTP MCP server ai4s-dataip ...</code> / <code>已添加成功</code> 后即完成配置，新开或重启对话即可直接调用本平台工具。</li>
            </ol>
            <McpGuideDiagram v-bind="guideExamples.cc" />
          </div>

          <div id="guide-agy" class="guide-block">
            <h3>Antigravity 配置指南</h3>
            <ol class="guide-steps">
              <li>打开 Antigravity，在左侧导航栏点击 <code>Plugins</code>。</li>
              <li>在右侧 <b>Customizations</b> 页面右上角，切换到 <code>Installed</code> 标签页。</li>
              <li>向下滚动找到并展开 <code>MCP Servers</code> 栏目，点击右侧的 <code>Copy Config File Path</code> 图标按钮，获取 MCP 配置文件路径（通常为 <code>~/.gemini/config/mcp_config.json</code>）。</li>
              <li>用文本编辑器或 IDE 打开该 <code>mcp_config.json</code> 文件，将本页领取个人密钥后在 <code>Antigravity</code> 标签页生成的 JSON 配置直接粘贴进去并保存（若文件中已有其他 <code>mcpServers</code> 项，仅将 <code>"ai4s-dataip": { ... }</code> 合并放入 <code>mcpServers</code> 对象内即可）。</li>
              <li>保存文件后，<b>重启 Antigravity</b> 即可生效；重启后在 <code>MCP Servers</code> 下即可看到已加载的 <code>ai4s-dataip</code> 服务。</li>
            </ol>
            <McpGuideDiagram v-bind="guideExamples.agyOpen" />
            <McpGuideDiagram v-bind="guideExamples.agyJson" />
          </div>

          <div id="guide-workbuddy" class="guide-block">
            <h3>WorkBuddy 配置指南</h3>
            <ol class="guide-steps">
              <li>打开 WorkBuddy，在左侧菜单点击 <code>专家·技能·连接器</code>，并在弹出子菜单中选择 <code>连接器</code>。</li>
              <li>点击页面右上角的 <code>自定义连接器</code> 按钮。</li>
              <li>在弹出的「MCP 服务管理」窗口右上角点击 <code>+ 添加 MCP</code>。</li>
              <li>将本页领取个人密钥后在 <code>WorkBuddy</code> 标签页生成的 JSON 配置粘贴到编辑框中（若已有其他 MCP 配置，仅将 <code>"ai4s-dataip": { ... }</code> 合并放入 <code>mcpServers</code> 内即可），随后点击 <code>保存</code>。</li>
              <li><b>首次使用需信任启用</b>：返回「MCP 服务管理」列表，找到 <code>ai4s-dataip</code>，点击右侧的 <code>信任</code> 按钮并确认开关已开启，即可在对话中使用。</li>
            </ol>
            <McpGuideDiagram v-bind="guideExamples.wbAdd" />
            <McpGuideDiagram v-bind="guideExamples.wbTrust" />
          </div>

          <div id="guide-dsh" class="guide-block">
            <h3>DeepSeek Harness 配置指南</h3>
            <p class="muted guide-version-note">
              注：以下教程基于 DeepSeek Harness <code>0.2.2-rc.1</code> 版本演示。如果之前尚未安装过 <code>dsh-mcp-skill-manager</code> 插件，建议先按步骤一完成安装，后续统一通过该插件管理 MCP 服务。
            </p>
            <h4 class="guide-subhead">第一步：安装 <code>dsh-mcp-skill-manager</code> 插件（已安装可跳过）</h4>
            <ol class="guide-steps">
              <li>打开 DeepSeek Harness，在左侧导航栏点击 <code>插件</code>。</li>
              <li>点击页面右上角的 <code>+ 添加插件</code> 按钮。</li>
              <li>在弹出的「添加插件」对话框中输入插件包名 <code>@sophiadata-ai/dsh-mcp-skill-manager</code>。</li>
              <li>确认安装源为 <code>npm 官方源</code>，点击 <code>安装</code>并等待插件启用。</li>
            </ol>
            <McpGuideDiagram v-bind="guideExamples.dshInstall" />

            <h4 class="guide-subhead">第二步：新增并配置本平台 MCP Server</h4>
            <ol class="guide-steps">
              <li>点击左下角菜单打开 <code>设置</code>（快捷键 <code>Ctrl + ,</code>）。</li>
              <li>在设置窗口左侧选择 <code>MCP 与 Skills</code>。</li>
              <li>点击右上角 <code>新增 Server</code> 按钮。</li>
              <li>在「新增 MCP Server」表单中按以下说明填写：
                <ul class="guide-sublist">
                  <li><b>名称</b>：填写可辨识的自定义名称（字母、数字、下划线或连字符，1～32 位，创建后不可修改），例如 <code>ai4s_brief</code>。</li>
                  <li><b>传输方式</b>：下拉选择 <code>streamable-http (远程)</code>。</li>
                  <li><b>服务地址</b>：填入本页顶部展示的服务地址 <code>{{ endpointUrl }}</code>。</li>
                  <li><b>请求头</b>：左侧键填写 <code>Authorization</code>，右侧值填写 <code>Bearer &lt;你在本页领取的个人Key&gt;</code>（注意 <code>Bearer</code> 后有一个英文空格）。</li>
                </ul>
              </li>
              <li>点击 <code>保存</code>即可生效，随后在会话中直接提问即可调用。</li>
            </ol>
            <McpGuideDiagram v-bind="guideExamples.dshConfig" />
          </div>
        </section>
      </main>
    </div>


  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { McpApi } from '../api'
import { guideExamples } from '../assets/mcpGuideExamples'
import McpGuideDiagram from '../components/McpGuideDiagram.vue'

const statusLoaded = ref(false)
const selfServiceEnabled = ref(false)
const passcodeConfigured = ref(false)
const endpointUrl = ref(`${window.location.origin}${import.meta.env.BASE_URL}mcp`)
const busy = ref(false)
const errorMsg = ref('')
const claimed = ref<any>(null)
const activeTab = ref<'codex' | 'cc' | 'agy' | 'workbuddy' | 'dsh'>('codex')
const copiedKey = ref('')
const activeSection = ref('mcp-intro')

const topNavItems = [
  { id: 'mcp-intro', label: 'MCP接入说明' },
  { id: 'mcp-claim', label: '领取个人密钥' },
  { id: 'mcp-capabilities', label: '内置能力一览' },
  { id: 'mcp-guide', label: '配置指南与示例' },
]

const guideSubNavItems = [
  { id: 'mcp-example', label: '使用示例' },
  { id: 'guide-codex', label: 'Codex' },
  { id: 'guide-cc', label: 'Claude Code' },
  { id: 'guide-agy', label: 'Antigravity' },
  { id: 'guide-workbuddy', label: 'WorkBuddy' },
  { id: 'guide-dsh', label: 'DeepSeek Harness' },
]

const allNavIds = [...topNavItems, ...guideSubNavItems].map((x) => x.id)

const form = reactive({
  owner_name: '',
  note: '',
  passcode: '',
})

const jsonSnippet = computed(() => {
  if (!claimed.value) return ''
  return JSON.stringify(
    {
      mcpServers: {
        'ai4s-dataip': {
          url: claimed.value.endpoint_url || endpointUrl.value,
          headers: {
            Authorization: `Bearer ${claimed.value.token}`,
          },
        },
      },
    },
    null,
    2
  )
})

const workbuddyJson = computed(() => {
  if (!claimed.value) return ''
  return JSON.stringify(
    {
      mcpServers: {
        'ai4s-dataip': {
          type: 'http',
          url: claimed.value.endpoint_url || endpointUrl.value,
          headers: {
            Authorization: `Bearer ${claimed.value.token}`,
          },
        },
      },
    },
    null,
    2
  )
})

const dshYaml = computed(() => {
  if (!claimed.value) return ''
  const url = claimed.value.endpoint_url || endpointUrl.value
  return [
    '- insert:',
    '    - id: mcp-ai4s-dataip',
    "      name: '@deepseek-ai/dsh-mcp-client'",
    '      config:',
    '        serverName: ai4s-dataip',
    '        transport: streamable-http',
    `        url: '${url}'`,
    '        headers:',
    `          Authorization: 'Bearer ${claimed.value.token}'`,
  ].join('\n')
})

const codexToml = computed(() => {
  if (!claimed.value) return ''
  const url = claimed.value.endpoint_url || endpointUrl.value
  return `[mcp_servers.ai4s_dataip]\nurl = "${url}"\nhttp_headers = { Authorization = "Bearer ${claimed.value.token}" }`
})

const ccCommand = computed(() => {
  if (!claimed.value) return ''
  const url = claimed.value.endpoint_url || endpointUrl.value
  return `claude mcp add --transport http ai4s-dataip "${url}" --header "Authorization: Bearer ${claimed.value.token}"`
})

function scrollToSection(id: string) {
  activeSection.value = id
  const el = document.getElementById(id)
  if (el) {
    const y = el.getBoundingClientRect().top + window.scrollY - 88
    window.scrollTo({ top: y, behavior: 'smooth' })
  }
}

function handleScroll() {
  const offset = 120
  let current = allNavIds[0]
  for (const id of allNavIds) {
    const el = document.getElementById(id)
    if (el && el.getBoundingClientRect().top <= offset) {
      current = id
    }
  }
  activeSection.value = current
}

async function copyText(text: string, key: string) {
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
    errorMsg.value = ''
    copiedKey.value = key
    setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 2000)
  } else {
    errorMsg.value = '浏览器拦截了自动复制，请手动全选复制。'
  }
}

async function loadStatus() {
  try {
    const res = await McpApi.selfServiceStatus()
    selfServiceEnabled.value = !!res.enabled
    passcodeConfigured.value = !!res.passcode_configured
    if (res.endpoint_url) endpointUrl.value = res.endpoint_url
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.detail || '无法获取自助领取状态'
  } finally {
    statusLoaded.value = true
  }
}

async function claim() {
  errorMsg.value = ''
  busy.value = true
  try {
    claimed.value = await McpApi.selfServiceClaim({
      owner_name: form.owner_name,
      note: form.note,
      passcode: form.passcode,
    })
    form.passcode = ''
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.detail || '领取失败，请检查口令或稍后重试'
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  loadStatus()
  window.addEventListener('scroll', handleScroll, { passive: true })
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', handleScroll)
})
</script>

<style scoped>
.mcp-page { min-height: 100vh; }
.mcp-page :deep(code), .mcp-page :deep(pre), .mcp-page code, .mcp-page pre, .token-box { font-family: "Cascadia Code", "Cascadia Mono", Consolas, monospace; }
.mcp-page .download-actions a { text-decoration: none; }
.mcp-shell { max-width: 1400px; }
.mcp-main section[id], .guide-block[id] { scroll-margin-top: 112px; }
.side-title { font-size: 12px; font-weight: 700; padding: 2px 4px 4px; letter-spacing: .04em; }
.mcp-subnav { display: grid; gap: 4px; margin: 2px 0 4px 12px; padding-left: 10px; border-left: 2px solid #cbe0ec; }
.mcp-subnav a { padding: 7px 10px; font-size: 13.5px; color: #667f90; }
.mcp-main { min-width: 0; display: flex; flex-direction: column; gap: 18px; }
.mcp-hero h1 { margin: 4px 0 12px; font-size: 28px; color: #174c70; }
.mcp-intro { margin: 0 0 10px; line-height: 1.75; color: #183247; font-size: 14.5px; }
.endpoint-pill { margin-top: 14px; padding: 10px 15px; background: #f3f8fb; border: 1px solid #d6e4ed; border-radius: 12px; font-size: 14px; display: inline-flex; gap: 6px; align-items: center; flex-wrap: wrap; max-width: 100%; }
.endpoint-pill code { font-weight: 700; color: #236e9f; word-break: break-all; }
.mcp-form { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-top: 16px; align-items: end; }
.mcp-form .field { font-size: 13px; font-weight: 600; color: #174c70; }
.mcp-form .field input { font-weight: 400; background: #fff; }
.full-span { grid-column: 1 / -1; }
.action-row { display: flex; gap: 10px; align-items: center; }
.result-panel { border-color: #9ed9be; background: #f7fdf9; }
.section-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.section-head h2, .panel h2 { margin: 0 0 12px; font-size: 19px; color: #174c70; }
.section-head h2 { margin-bottom: 0; }
.token-box { background: #163042; color: #eef5fa; padding: 13px 15px; border-radius: 12px; font-size: 13px; overflow-x: auto; margin: 12px 0 16px; }
.tab-bar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.tab-btn { padding: 8px 14px; border: 1px solid #d6e4ed; border-radius: 10px; background: #fff; color: #174c70; cursor: pointer; font-size: 13px; font-weight: 600; transition: .15s; }
.tab-btn.active { background: #236e9f; color: #fff; border-color: #236e9f; }
.snippet-box { background: #fff; border: 1px solid #dbe7ef; border-radius: 12px; padding: 14px 16px; }
.snippet-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 13px; color: #526f82; gap: 8px; flex-wrap: wrap; }
.snippet-box pre { margin: 0; background: #f3f8fb; padding: 11px 13px; border-radius: 9px; font-size: 12.5px; overflow-x: auto; color: #183247; }
.cap-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-top: 10px; }
.cap-card { background: #f6fafc; border: 1px solid #dbe7ef; border-radius: 14px; padding: 16px; border-top: 3px solid #e78a4d; }
.cap-card h3 { margin: 0 0 10px; font-size: 15px; color: #174c70; }
.cap-card ul { margin: 0; padding-left: 18px; font-size: 13px; line-height: 1.75; color: #365063; }
.cap-card code { color: #236e9f; font-weight: 600; }
.guide-block { padding: 18px 0; border-top: 1px solid #e4edf3; }
.guide-block:first-of-type { border-top: 0; padding-top: 4px; }
.guide-block h3 { margin: 0 0 10px; font-size: 16px; color: #174c70; border-left: 4px solid #e78a4d; padding-left: 10px; }
.guide-version-note { margin: 0 0 12px; font-size: 13.5px; line-height: 1.7; background: #f3f8fb; border: 1px solid #dbe7ef; border-radius: 10px; padding: 9px 13px; }
.guide-version-note code { background: #e3eff7; color: #236e9f; padding: 1px 5px; border-radius: 4px; font-size: 12.5px; font-weight: 600; }
.guide-subhead { margin: 18px 0 8px; font-size: 14.5px; color: #174c70; font-weight: 700; }
.guide-subhead code { background: #edf4f8; color: #236e9f; padding: 1px 6px; border-radius: 5px; font-size: 13px; }
.guide-desc { margin: 0 0 10px; font-size: 13.8px; line-height: 1.8; color: #183247; }
.guide-desc code { background: #edf4f8; color: #236e9f; padding: 1px 6px; border-radius: 5px; font-size: 12.8px; font-weight: 600; }
.guide-steps { margin: 0 0 14px; padding-left: 20px; line-height: 1.85; font-size: 14px; color: #183247; }
.guide-steps code { background: #edf4f8; color: #236e9f; padding: 1px 6px; border-radius: 5px; font-size: 13px; font-weight: 600; }
.guide-sublist { margin: 6px 0 8px; padding-left: 20px; line-height: 1.85; }
.cc-figure img { max-width: 780px; width: 100%; }
.agy-open-figure img { max-width: 920px; width: 100%; }
.agy-json-figure img { max-width: 680px; width: 100%; }
.wb-add-figure img { max-width: 880px; width: 100%; }
.wb-trust-figure img { max-width: 560px; width: 100%; }
.dsh-figure img { max-width: 880px; width: 100%; }
.coming-block { padding: 14px 0; }
.coming-soon { margin: 6px 0 0 14px; color: #718697; font-style: italic; font-size: 14px; }
.warn-box { border-color: #efad77; background: #fffaf3; }
.button.compact { padding: 6px 11px; font-size: 12px; border-radius: 8px; }
@media (max-width: 960px) {
  .mcp-form, .cap-grid { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .mcp-shell .side { display: none; }
  .mcp-shell :deep(.mobile-directory-button) { display: block; position: fixed; right: 12px; bottom: max(18px, env(safe-area-inset-bottom)); z-index: 40; border: 0; border-radius: 999px; padding: 11px 15px; background: #236e9f; color: #fff; font-weight: 700; box-shadow: 0 5px 20px #18324744; }
  .mcp-shell :deep(.mobile-directory-backdrop) { display: flex; position: fixed; inset: 0; z-index: 50; background: #18324766; align-items: flex-end; justify-content: center; }
  .mcp-shell :deep(.mobile-directory-backdrop[hidden]) { display: none !important; }
  .mcp-shell :deep(.mobile-directory) { width: 100%; max-height: 75vh; overflow-y: auto; padding: 16px 16px max(16px, env(safe-area-inset-bottom)); background: #fff; border-radius: 18px 18px 0 0; box-shadow: 0 -8px 28px #18324722; outline: none; }
  .mcp-shell :deep(.mobile-directory-header) { display: flex; align-items: center; justify-content: space-between; padding: 0 6px 8px; color: #174c70; }
  .mcp-shell :deep(.mobile-directory button) { width: 100%; min-height: 44px; display: flex; justify-content: space-between; align-items: center; padding: 10px 12px; border: 0; border-radius: 9px; background: transparent; color: #526f82; text-align: left; }
  .mcp-shell :deep(.mobile-directory-header button) { width: 44px; justify-content: center; font-size: 26px; }
  .mcp-shell :deep(.mobile-directory button.active) { background: #e8f2f8; color: #236e9f; font-weight: 700; box-shadow: inset 3px 0 #e78a4d; }
}
@media (max-width: 650px) {
  .mcp-page .topbar .brand span:last-child { white-space: normal; line-height: 1.3; }
  .mcp-hero h1 { font-size: 22px; }
  .mcp-main .panel { padding: 16px 14px; }
}
</style>
