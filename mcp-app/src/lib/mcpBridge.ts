import { reactive, ref } from 'vue';
import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

export interface HostState {
  connected: boolean;
  standalonePreview: boolean;
  theme: 'light' | 'dark';
  isInline: boolean;
  maxHeight: number | null;
  canCallTools: boolean;
  canSendMessage: boolean;
  canUpdateContext: boolean;
  canOpenLink: boolean;
  loading: boolean;
  toolName: string;
  toolArgs: Record<string, any>;
  toolResult: Record<string, any> | null;
  lastError: string;
}

export const hostState = reactive<HostState>({
  connected: false,
  standalonePreview: false,
  theme: 'light',
  isInline: false,
  maxHeight: null,
  canCallTools: false,
  canSendMessage: false,
  canUpdateContext: false,
  canOpenLink: false,
  loading: false,
  toolName: '',
  toolArgs: {},
  toolResult: null,
  lastError: '',
});

export const toastMessage = ref('');
let toastTimer: number | null = null;

export function showToast(msg: string, ms = 2600): void {
  toastMessage.value = msg;
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastMessage.value = '';
  }, ms);
}

let appInstance: App | null = null;

function applyThemeToDom(theme: 'light' | 'dark'): void {
  hostState.theme = theme;
  document.documentElement.setAttribute('data-theme', theme);
  document.documentElement.classList.toggle('dark', theme === 'dark');
  document.documentElement.classList.toggle('light', theme === 'light');
  try {
    applyDocumentTheme(theme);
  } catch {
    // Ignore outside host
  }
}

function parseToolResult(result: any): Record<string, any> | null {
  if (!result || typeof result !== 'object') return null;
  if (result.structuredContent && typeof result.structuredContent === 'object') {
    return result.structuredContent as Record<string, any>;
  }
  const content = Array.isArray(result.content) ? result.content : [];
  const textBlock = content.find((c: any) => c && c.type === 'text' && typeof c.text === 'string');
  if (textBlock) {
    try {
      const parsed = JSON.parse(textBlock.text);
      if (parsed && typeof parsed === 'object') return parsed;
    } catch {
      return { text: textBlock.text };
    }
  }
  return null;
}

export function inferToolName(data: Record<string, any> | null): string {
  if (!data) return '';
  if (typeof data._tool === 'string' && data._tool) return data._tool;
  if (data.view === 'workbench' || data.initial_state) return 'open_ai4s_workbench';
  if (Array.isArray(data.provinces) && typeof data.total_provinces === 'number') return 'dataip_overview';
  if (Array.isArray(data.periods) && Array.isArray(data.series)) return 'dataip_province_trends';
  if (Array.isArray(data.cells) && Array.isArray(data.industries)) return 'dataip_province_industry_matrix';
  if (data.concentration && Array.isArray(data.top_holders)) return 'dataip_holder_analytics';
  if (Array.isArray(data.core_fields) && Array.isArray(data.provinces)) return 'dataip_schema_matrix';
  if (Array.isArray(data.top_sources) && data.paper_institutions) return 'brief_temporal_trends';
  if (Array.isArray(data.by_issue) && Array.isArray(data.items)) return 'brief_semantic_landscape';
  if (Array.isArray(data.columns) && Array.isArray(data.rows)) return 'run_readonly_sql';
  if (Array.isArray(data.issues) && typeof data.total_returned === 'number') return 'list_brief_issues';
  if (typeof data.overview === 'string' && Array.isArray(data.highlights)) return 'get_issue_overview';
  if (Array.isArray(data.fields) && data.schema_source) return 'get_province_schema';
  if (data.details && data.fields && typeof data.id === 'number') return 'get_dataip_record_detail';
  if (Array.isArray(data.items) && data.items[0]?.score !== undefined) return 'semantic_search_briefs';
  if (Array.isArray(data.items) && data.items[0]?.issue_number !== undefined) return 'search_brief_items';
  if (Array.isArray(data.items) && data.items[0]?.province_code !== undefined) return 'search_dataip_records';
  if (Array.isArray(data.buckets) && data.group_by) return 'aggregate_dataip_stats';
  return '';
}

function syncHostContext(ctx: any): void {
  if (!ctx) return;
  if (ctx.theme === 'dark' || ctx.theme === 'light') {
    applyThemeToDom(ctx.theme);
  }
  if (ctx.styles?.variables) {
    try {
      applyHostStyleVariables(ctx.styles.variables);
    } catch {
      // Ignore
    }
  }
  const maxH = ctx.containerDimensions?.maxHeight;
  if (typeof maxH === 'number' && maxH > 0) {
    hostState.maxHeight = maxH;
    hostState.isInline = true;
    document.body.classList.add('mode-inline');
  } else {
    hostState.maxHeight = null;
    hostState.isInline = false;
    document.body.classList.remove('mode-inline');
  }
}

export async function connectMcpApp(): Promise<void> {
  if (appInstance) return;

  // Detect standalone browser preview (not embedded in an iframe host)
  const inIframe = (() => {
    try {
      return window.self !== window.top;
    } catch {
      return true;
    }
  })();

  if (!inIframe) {
    hostState.standalonePreview = true;
    hostState.connected = true;
    const prefersDark = window.matchMedia?.('(prefers-color-scheme: dark)').matches;
    applyThemeToDom(prefersDark ? 'dark' : 'light');
    return;
  }

  const app = new App({ name: 'AI4S DataIP & Briefs', version: '2.0.0' }, {});
  appInstance = app;

  // Register ALL handlers BEFORE connect() per SEP-1865 lifecycle
  app.ontoolinput = ({ arguments: args }: any) => {
    hostState.loading = true;
    hostState.lastError = '';
    hostState.toolArgs = args && typeof args === 'object' ? args : {};
  };

  app.ontoolresult = (result: any) => {
    hostState.loading = false;
    const parsed = parseToolResult(result);
    hostState.toolResult = parsed;
    const detected = inferToolName(parsed);
    if (detected) hostState.toolName = detected;
    if (parsed?.error) {
      hostState.lastError = String(parsed.error);
    }
  };

  app.ontoolcancelled = () => {
    hostState.loading = false;
  };

  app.onhostcontextchanged = (ctx: any) => {
    syncHostContext(ctx);
  };

  try {
    await app.connect();
    hostState.connected = true;
    const ctx = app.getHostContext();
    syncHostContext(ctx);
    const caps: any = app.getHostCapabilities() || {};
    hostState.canCallTools = Boolean(caps.serverTools !== false);
    hostState.canSendMessage = Boolean(caps.message);
    hostState.canUpdateContext = Boolean(caps.updateModelContext);
    hostState.canOpenLink = Boolean(caps.openLinks);
  } catch (err: any) {
    hostState.lastError = String(err?.message || err || '连接宿主失败');
  }
}

export async function callServerTool<T = Record<string, any>>(
  name: string,
  args: Record<string, any> = {},
): Promise<T> {
  if (!appInstance) {
    throw new Error('当前处于独立预览模式，未连接到 MCP Server');
  }
  const res = await appInstance.callServerTool({ name, arguments: args });
  const parsed = parseToolResult(res);
  if (!parsed) {
    throw new Error(`工具 ${name} 返回空结果`);
  }
  if ((res as any)?.isError && parsed.error) {
    throw new Error(String(parsed.error));
  }
  if (parsed.error) {
    throw new Error(String(parsed.error));
  }
  return parsed as T;
}

export async function attachContextToNextMessage(text: string): Promise<boolean> {
  if (!appInstance || !hostState.canUpdateContext) {
    showToast('当前视图不支持挂载对话上下文，已改用复制');
    await copyText(text);
    return false;
  }
  await appInstance.updateModelContext({
    content: [{ type: 'text', text }],
  });
  showToast('已挂载到你的下一条对话输入框');
  return true;
}

export async function sendMessageToConversation(text: string): Promise<boolean> {
  if (!appInstance || !hostState.canSendMessage) {
    showToast('当前视图无对话流（如全局页），已复制分析指令');
    await copyText(text);
    return false;
  }
  await appInstance.sendMessage({
    role: 'user',
    content: [{ type: 'text', text }],
  });
  showToast('已发送分析请求到当前对话');
  return true;
}

export async function openExternalUrl(url: string): Promise<void> {
  if (!url || !/^https?:\/\//i.test(url)) return;
  if (appInstance && hostState.canOpenLink) {
    await appInstance.openLink({ url });
  } else {
    window.open(url, '_blank', 'noopener,noreferrer');
  }
}

export async function copyText(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      showToast('已复制到剪贴板');
      return true;
    }
  } catch {
    // Fallback below
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    if (ok) {
      showToast('已复制到剪贴板');
      return true;
    }
  } catch {
    // Ignore
  }
  showToast('浏览器限制剪贴板访问，请在弹窗中手动复制');
  return false;
}

export function downloadTextFile(filename: string, content: string, mime = 'text/plain;charset=utf-8'): boolean {
  try {
    const blob = new Blob([mime.includes('csv') ? '\uFEFF' + content : content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast(`已导出 ${filename}`);
    return true;
  } catch {
    return false;
  }
}

export function togglePreviewTheme(): void {
  applyThemeToDom(hostState.theme === 'dark' ? 'light' : 'dark');
}
