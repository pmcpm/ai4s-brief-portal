export interface ProvinceOverview {
  code: string;
  name: string;
  parent: string;
  record_count: number;
  dated_count: number;
  earliest_publish_date: string | null;
  latest_publish_date: string | null;
  active_publish_days: number;
  note: string;
}

export interface DataipOverviewPayload {
  _tool?: string;
  total_provinces: number;
  total_records: number;
  provinces: ProvinceOverview[];
}

export interface DataipRecordItem {
  id: number;
  province_code: string;
  province_name: string;
  registration_number: string;
  certificate_number: string;
  title: string;
  holder: string;
  registered_on: string | null;
  industry: string;
  gb_industries?: string[];
  status: string;
  visible: boolean;
}

export interface DataipSearchPayload {
  _tool?: string;
  total: number;
  offset: number;
  limit: number;
  returned: number;
  items: DataipRecordItem[];
  error?: string;
}

export interface DataipDetailPayload {
  _tool?: string;
  id: number;
  province_code: string;
  province_name: string;
  registration_number: string;
  certificate_number: string;
  title: string;
  holder: string;
  registered_on: string | null;
  industry: string;
  status: string;
  source_url: string;
  visible: boolean;
  fields: Record<string, any>;
  details: Record<string, any[]>;
  error?: string;
}

export interface BriefIssueItem {
  id: number;
  number: number;
  period_start: string | null;
  period_end: string | null;
  display_date_text: string;
  published_at: string | null;
  item_count: number;
  has_overview: boolean;
  overview_preview: string;
}

export interface BriefItemRecord {
  id: number;
  issue_number: number;
  issue_period?: string;
  category: string;
  title: string;
  content: string;
  source_name: string;
  normalized_source?: string;
  source_channel?: string;
  source_url: string;
  paper_institution?: string;
  paper_venue?: string;
  paper_publish_time?: string;
  score?: number | null;
}

export interface UserBookmark {
  id: number;
  item_type: 'dataip' | 'brief';
  ref_id: number;
  title: string;
  subtitle: string;
  meta: Record<string, any>;
  note: string;
  created_at: string | null;
}

export interface SqlBookmark {
  id: number;
  name: string;
  sql_text: string;
  description: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface GbIndustryDef {
  code: string;
  name: string;
  label: string;
}

export interface BootstrapPayload {
  owner_name: string;
  overview: DataipOverviewPayload;
  issues: BriefIssueItem[];
  categories: { key: string; name: string }[];
  gb_industries: GbIndustryDef[];
  brief_channels: string[];
  bookmarks: UserBookmark[];
  sql_bookmarks: SqlBookmark[];
}
