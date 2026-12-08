import type { BootstrapPayload } from './types';

// Data used by the standalone Vite preview. All values are fictional.
const demoRegions = [
  { code: 'zhejiang', name: '浙江省', parent: '', record_count: 48 },
  { code: 'jiangsu', name: '江苏省', parent: '', record_count: 35 },
  { code: 'guangdong', name: '广东省', parent: '', record_count: 31 },
  { code: 'shenzhen', name: '广东省深圳市', parent: '广东省', record_count: 16 },
  { code: 'anhui', name: '安徽省', parent: '', record_count: 22 },
  { code: 'beijing', name: '北京市', parent: '', record_count: 26 },
];

export const DEMO_BOOTSTRAP: BootstrapPayload = {
  owner_name: '虚构数据演示',
  overview: {
    total_provinces: demoRegions.length,
    total_records: demoRegions.reduce((total, region) => total + region.record_count, 0),
    provinces: demoRegions.map((region) => ({
      ...region,
      dated_count: region.record_count,
      earliest_publish_date: '2025-01-08',
      latest_publish_date: '2025-03-24',
      active_publish_days: 12,
      note: '',
    })),
  },
  issues: [
    { id: 1, number: 1, period_start: '2025-01-01', period_end: '2025-01-31', display_date_text: '', published_at: '2025-02-03', item_count: 1, has_overview: true, overview_preview: '例示研究团队使用模拟数据评估检索工具。' },
    { id: 2, number: 2, period_start: '2025-02-01', period_end: '2025-02-28', display_date_text: '', published_at: '2025-03-03', item_count: 2, has_overview: true, overview_preview: '示例简报涵盖材料数据集和开放工具。' },
  ],
  categories: [
    { key: 'policy', name: '政策规划' },
    { key: 'industry', name: '产业动态' },
    { key: 'standards', name: '技术标准化' },
    { key: 'technology', name: '技术动态' },
    { key: 'research', name: '研究进展' },
  ],
  gb_industries: [
    { code: 'I', name: '信息传输、软件和信息技术服务业', label: 'I 信息传输、软件和信息技术服务业' },
    { code: 'C', name: '制造业', label: 'C 制造业' },
    { code: 'F', name: '批发和零售业', label: 'F 批发和零售业' },
    { code: 'M', name: '科学研究和技术服务业', label: 'M 科学研究和技术服务业' },
  ],
  brief_channels: ['国内监测媒体与公众号', '学术期刊与预印本', '国内外政府与标准组织', '其他与未标注'],
  bookmarks: [],
  sql_bookmarks: [
    {
      id: 1,
      name: '各省登记总量排行',
      sql_text: 'SELECT s.name, COUNT(*) AS cnt FROM dataip_records r JOIN dataip_sources s ON r.source_id = s.id GROUP BY s.name ORDER BY cnt DESC',
      description: '预览示例书签',
      created_at: '2025-03-25T00:00:00',
      updated_at: '2025-03-25T00:00:00',
    },
  ],
};
