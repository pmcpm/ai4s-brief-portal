import { reactive } from 'vue';
import type { SqlBookmark, UserBookmark } from './types';
import { callServerTool, hostState, showToast } from './mcpBridge';

export const workspaceStore = reactive({
  ownerName: '',
  bookmarks: [] as UserBookmark[],
  sqlBookmarks: [] as SqlBookmark[],
  syncing: false,
  loaded: false,
});

export function isBookmarked(itemType: 'dataip' | 'brief', refId: number): boolean {
  return workspaceStore.bookmarks.some((b) => b.item_type === itemType && b.ref_id === refId);
}

export async function refreshWorkspaceState(): Promise<void> {
  if (!hostState.canCallTools) return;
  try {
    const res = await callServerTool<{ bookmarks: UserBookmark[]; sql_bookmarks: SqlBookmark[] }>(
      'app_workspace_state',
      { action: 'list' },
    );
    workspaceStore.bookmarks = res.bookmarks || [];
    workspaceStore.sqlBookmarks = res.sql_bookmarks || [];
    workspaceStore.loaded = true;
  } catch {
    // Silent if not available
  }
}

export async function toggleBookmark(payload: {
  item_type: 'dataip' | 'brief';
  ref_id: number;
  title: string;
  subtitle?: string;
  meta?: Record<string, any>;
}): Promise<void> {
  const exists = isBookmarked(payload.item_type, payload.ref_id);
  if (!hostState.canCallTools) {
    // Local fallback in preview mode
    if (exists) {
      workspaceStore.bookmarks = workspaceStore.bookmarks.filter(
        (b) => !(b.item_type === payload.item_type && b.ref_id === payload.ref_id),
      );
      showToast('已从调研篮移除');
    } else {
      workspaceStore.bookmarks.unshift({
        id: Date.now(),
        item_type: payload.item_type,
        ref_id: payload.ref_id,
        title: payload.title,
        subtitle: payload.subtitle || '',
        meta: payload.meta || {},
        note: '',
        created_at: new Date().toISOString(),
      });
      showToast('已加入调研篮');
    }
    return;
  }

  workspaceStore.syncing = true;
  try {
    const res = await callServerTool<{ bookmarks: UserBookmark[]; sql_bookmarks: SqlBookmark[] }>(
      'app_workspace_state',
      exists
        ? { action: 'remove_bookmark', item_type: payload.item_type, ref_id: payload.ref_id }
        : {
            action: 'add_bookmark',
            item_type: payload.item_type,
            ref_id: payload.ref_id,
            title: payload.title,
            subtitle: payload.subtitle || '',
            meta: payload.meta || {},
          },
    );
    workspaceStore.bookmarks = res.bookmarks || [];
    workspaceStore.sqlBookmarks = res.sql_bookmarks || [];
    showToast(exists ? '已从调研篮移除' : '已持久化保存至个人调研篮');
  } catch (err: any) {
    showToast(`操作失败：${err?.message || err}`);
  } finally {
    workspaceStore.syncing = false;
  }
}

export async function clearBookmarks(itemType: '' | 'dataip' | 'brief' = ''): Promise<void> {
  if (!hostState.canCallTools) {
    workspaceStore.bookmarks = itemType
      ? workspaceStore.bookmarks.filter((b) => b.item_type !== itemType)
      : [];
    return;
  }
  workspaceStore.syncing = true;
  try {
    const res = await callServerTool<{ bookmarks: UserBookmark[]; sql_bookmarks: SqlBookmark[] }>(
      'app_workspace_state',
      { action: 'clear_bookmarks', item_type: itemType },
    );
    workspaceStore.bookmarks = res.bookmarks || [];
    showToast('已清空调研篮');
  } catch (err: any) {
    showToast(`清空失败：${err?.message || err}`);
  } finally {
    workspaceStore.syncing = false;
  }
}

export async function saveSqlBookmark(name: string, sqlText: string, description = ''): Promise<boolean> {
  if (!hostState.canCallTools) {
    workspaceStore.sqlBookmarks.unshift({
      id: Date.now(),
      name,
      sql_text: sqlText,
      description,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    showToast('已保存 SQL 书签（预览模式）');
    return true;
  }
  workspaceStore.syncing = true;
  try {
    const res = await callServerTool<{ bookmarks: UserBookmark[]; sql_bookmarks: SqlBookmark[] }>(
      'app_workspace_state',
      { action: 'save_sql', name, sql_text: sqlText, description },
    );
    workspaceStore.sqlBookmarks = res.sql_bookmarks || [];
    showToast('SQL 书签已保存至个人工作区');
    return true;
  } catch (err: any) {
    showToast(`保存失败：${err?.message || err}`);
    return false;
  } finally {
    workspaceStore.syncing = false;
  }
}

export async function deleteSqlBookmark(id: number): Promise<void> {
  if (!hostState.canCallTools) {
    workspaceStore.sqlBookmarks = workspaceStore.sqlBookmarks.filter((s) => s.id !== id);
    return;
  }
  workspaceStore.syncing = true;
  try {
    const res = await callServerTool<{ bookmarks: UserBookmark[]; sql_bookmarks: SqlBookmark[] }>(
      'app_workspace_state',
      { action: 'delete_sql', id },
    );
    workspaceStore.sqlBookmarks = res.sql_bookmarks || [];
    showToast('已删除 SQL 书签');
  } catch (err: any) {
    showToast(`删除失败：${err?.message || err}`);
  } finally {
    workspaceStore.syncing = false;
  }
}

export function formatBookmarksAsContext(items: UserBookmark[]): string {
  const dataip = items.filter((b) => b.item_type === 'dataip');
  const briefs = items.filter((b) => b.item_type === 'brief');
  const lines: string[] = ['【AI4S 调研篮精选条目】'];
  if (dataip.length) {
    lines.push(`\n### 数据知识产权记录（${dataip.length} 条）`);
    for (const b of dataip) {
      const m = b.meta || {};
      lines.push(
        `- [ID:${b.ref_id}] **${b.title}** | 省市：${m.province_name || '-'} | 主体：${m.holder || '-'} | 行业：${m.industry || '-'} | 日期：${m.registered_on || '-'} | 登记号：${m.registration_number || '-'}`,
      );
    }
  }
  if (briefs.length) {
    lines.push(`\n### AI4S 科技快报条目（${briefs.length} 条）`);
    for (const b of briefs) {
      const m = b.meta || {};
      lines.push(
        `- [第${m.issue_number || '?'}期 / ${m.category || '快报'} / ID:${b.ref_id}] **${b.title}**（来源：${m.normalized_source || m.source_name || '-'}）`,
      );
      if (m.content_preview) {
        lines.push(`  摘要：${String(m.content_preview).slice(0, 220)}`);
      }
    }
  }
  return lines.join('\n');
}
