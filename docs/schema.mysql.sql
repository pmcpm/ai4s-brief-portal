-- MySQL 5.7 schema compiled from SQLAlchemy model metadata.
-- Apply to an empty database selected by the operator.

CREATE TABLE ai_model_configs (
	slot VARCHAR(32) NOT NULL,
	base_url VARCHAR(1000) NOT NULL,
	api_key TEXT NOT NULL,
	model VARCHAR(255) NOT NULL,
	enabled BOOL NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (slot)
);

CREATE TABLE category_definitions (
	`key` VARCHAR(64) NOT NULL,
	name VARCHAR(64) NOT NULL,
	position INTEGER NOT NULL,
	PRIMARY KEY (`key`),
	UNIQUE (name)
);

CREATE TABLE dataip_sources (
	id INTEGER NOT NULL AUTO_INCREMENT,
	code VARCHAR(32) NOT NULL,
	name VARCHAR(64) NOT NULL,
	parent VARCHAR(64) NOT NULL,
	source_url VARCHAR(2000) NOT NULL,
	adapter VARCHAR(64) NOT NULL,
	enabled BOOL NOT NULL,
	last_success_at DATETIME,
	PRIMARY KEY (id),
	UNIQUE (code)
);

CREATE TABLE dedup_decision_cache (
	cache_key VARCHAR(64) NOT NULL,
	decision JSON NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (cache_key)
);

CREATE TABLE embedding_runs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	status VARCHAR(20) NOT NULL,
	issue_max INTEGER NOT NULL,
	requested_model VARCHAR(128) NOT NULL,
	dimension INTEGER NOT NULL,
	total_count INTEGER NOT NULL,
	completed_count INTEGER NOT NULL,
	failed_count INTEGER NOT NULL,
	error TEXT NOT NULL,
	started_at DATETIME,
	finished_at DATETIME,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id)
);

CREATE TABLE import_runs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	issue_number INTEGER NOT NULL,
	source_start DATE NOT NULL,
	source_end DATE NOT NULL,
	status VARCHAR(20) NOT NULL,
	progress_stage VARCHAR(32) NOT NULL,
	progress_current INTEGER NOT NULL,
	progress_total INTEGER NOT NULL,
	fetched_count INTEGER NOT NULL,
	imported_count INTEGER NOT NULL,
	pending_count INTEGER NOT NULL,
	deduplicated_count INTEGER NOT NULL,
	dedup_pending_count INTEGER NOT NULL,
	dedup_error TEXT NOT NULL,
	error TEXT NOT NULL,
	warnings JSON NOT NULL,
	started_at DATETIME NOT NULL,
	finished_at DATETIME,
	PRIMARY KEY (id)
);

CREATE TABLE issues (
	id INTEGER NOT NULL AUTO_INCREMENT,
	number INTEGER NOT NULL,
	period_start DATE NOT NULL,
	period_end DATE NOT NULL,
	source_start DATE NOT NULL,
	source_end DATE NOT NULL,
	status VARCHAR(20) NOT NULL,
	overview TEXT NOT NULL,
	overview_source VARCHAR(20) NOT NULL,
	overview_generated_at DATETIME,
	overview_generation_error TEXT NOT NULL,
	overview_supporting_items JSON NOT NULL,
	overview_candidate TEXT NOT NULL,
	overview_candidate_supporting_items JSON NOT NULL,
	published_at DATETIME,
	pdf_path VARCHAR(1000),
	pdf_version INTEGER NOT NULL,
	pdf_error TEXT NOT NULL,
	category_order JSON NOT NULL,
	category_config JSON NOT NULL,
	source_kind VARCHAR(20) NOT NULL,
	source_document_path VARCHAR(1000) NOT NULL,
	source_document_name VARCHAR(1000) NOT NULL,
	display_date_text VARCHAR(255) NOT NULL,
	publisher_names JSON NOT NULL,
	editorial_contacts JSON NOT NULL,
	product_intro TEXT NOT NULL,
	product_statement TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id)
);

CREATE TABLE brief_items (
	id INTEGER NOT NULL AUTO_INCREMENT,
	issue_id INTEGER NOT NULL,
	feishu_record_id VARCHAR(128) NOT NULL,
	dynamic_id VARCHAR(64) NOT NULL,
	category VARCHAR(32) NOT NULL,
	category_key VARCHAR(64) NOT NULL,
	classification_source VARCHAR(20) NOT NULL,
	source_kind VARCHAR(20) NOT NULL,
	title TEXT NOT NULL,
	content TEXT NOT NULL,
	source_name VARCHAR(500) NOT NULL,
	source_url VARCHAR(2000) NOT NULL,
	contributor VARCHAR(255) NOT NULL,
	patent_source VARCHAR(255) NOT NULL,
	patent_number VARCHAR(255) NOT NULL,
	paper_language VARCHAR(64) NOT NULL,
	paper_type VARCHAR(128) NOT NULL,
	paper_english_title TEXT NOT NULL,
	paper_publish_time VARCHAR(255) NOT NULL,
	paper_institution TEXT NOT NULL,
	paper_venue TEXT NOT NULL,
	submitted_at DATETIME NOT NULL,
	feishu_updated_at DATETIME,
	is_active BOOL NOT NULL,
	manual_deleted BOOL NOT NULL,
	manual_overrides JSON NOT NULL,
	dedup_excluded BOOL NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(issue_id) REFERENCES issues (id) ON DELETE CASCADE
);

CREATE TABLE dataip_records (
	id INTEGER NOT NULL AUTO_INCREMENT,
	source_id INTEGER NOT NULL,
	identity_hash VARCHAR(64) NOT NULL,
	source_key VARCHAR(255) NOT NULL,
	registration_number VARCHAR(255) NOT NULL,
	certificate_number VARCHAR(255) NOT NULL,
	title TEXT NOT NULL,
	holder TEXT NOT NULL,
	registered_on DATE,
	status VARCHAR(128) NOT NULL,
	industry VARCHAR(255) NOT NULL,
	source_url VARCHAR(2000) NOT NULL,
	visible BOOL NOT NULL,
	raw JSON NOT NULL,
	mapping_version VARCHAR(32) NOT NULL,
	content_hash VARCHAR(64) NOT NULL,
	first_seen_at DATETIME NOT NULL,
	last_seen_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(source_id) REFERENCES dataip_sources (id),
	UNIQUE (identity_hash)
);

CREATE TABLE dataip_runs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	source_id INTEGER NOT NULL,
	operation VARCHAR(24) NOT NULL,
	status VARCHAR(32) NOT NULL,
	records_seen INTEGER NOT NULL,
	inserted INTEGER NOT NULL,
	updated INTEGER NOT NULL,
	failed INTEGER NOT NULL,
	unavailable INTEGER NOT NULL,
	phase VARCHAR(32) NOT NULL,
	list_complete BOOL NOT NULL,
	checkpoint JSON NOT NULL,
	error TEXT NOT NULL,
	started_at DATETIME NOT NULL,
	finished_at DATETIME,
	PRIMARY KEY (id),
	FOREIGN KEY(source_id) REFERENCES dataip_sources (id)
);

CREATE TABLE dataip_source_details (
	id INTEGER NOT NULL AUTO_INCREMENT,
	source_id INTEGER NOT NULL,
	kind VARCHAR(64) NOT NULL,
	ordinal INTEGER NOT NULL,
	fields JSON NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_dataip_source_detail UNIQUE (source_id, kind, ordinal),
	FOREIGN KEY(source_id) REFERENCES dataip_sources (id)
);

CREATE TABLE wechat_import_batches (
	id INTEGER NOT NULL AUTO_INCREMENT,
	issue_id INTEGER NOT NULL,
	filename VARCHAR(1000) NOT NULL,
	status VARCHAR(32) NOT NULL,
	total_count INTEGER NOT NULL,
	processed_count INTEGER NOT NULL,
	keep_count INTEGER NOT NULL,
	reject_count INTEGER NOT NULL,
	error_count INTEGER NOT NULL,
	error TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	finished_at DATETIME,
	PRIMARY KEY (id),
	FOREIGN KEY(issue_id) REFERENCES issues (id) ON DELETE CASCADE
);

CREATE TABLE attachments (
	id INTEGER NOT NULL AUTO_INCREMENT,
	item_id INTEGER NOT NULL,
	file_token VARCHAR(255) NOT NULL,
	filename VARCHAR(1000) NOT NULL,
	mime_type VARCHAR(255) NOT NULL,
	local_path VARCHAR(1000) NOT NULL,
	sha256 VARCHAR(64) NOT NULL,
	caption TEXT NOT NULL,
	is_deleted BOOL NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_attachment_item_token UNIQUE (item_id, file_token),
	FOREIGN KEY(item_id) REFERENCES brief_items (id) ON DELETE CASCADE
);

CREATE TABLE brief_item_embeddings (
	id INTEGER NOT NULL AUTO_INCREMENT,
	item_id INTEGER NOT NULL,
	requested_model VARCHAR(128) NOT NULL,
	response_model VARCHAR(128) NOT NULL,
	dimension INTEGER NOT NULL,
	prompt_version VARCHAR(64) NOT NULL,
	title_hash VARCHAR(64) NOT NULL,
	content_hash VARCHAR(64) NOT NULL,
	title_vector BLOB,
	content_vector BLOB,
	status VARCHAR(20) NOT NULL,
	error TEXT NOT NULL,
	retry_count INTEGER NOT NULL,
	generated_at DATETIME,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(item_id) REFERENCES brief_items (id) ON DELETE CASCADE
);

CREATE TABLE dataip_details (
	id INTEGER NOT NULL AUTO_INCREMENT,
	record_id INTEGER NOT NULL,
	kind VARCHAR(64) NOT NULL,
	ordinal INTEGER NOT NULL,
	fields JSON NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_dataip_detail UNIQUE (record_id, kind, ordinal),
	FOREIGN KEY(record_id) REFERENCES dataip_records (id) ON DELETE CASCADE
);

CREATE TABLE dedup_groups (
	id INTEGER NOT NULL AUTO_INCREMENT,
	issue_id INTEGER NOT NULL,
	fingerprint VARCHAR(255) NOT NULL,
	status VARCHAR(20) NOT NULL,
	master_item_id INTEGER,
	final_category VARCHAR(32) NOT NULL,
	decision_method VARCHAR(32) NOT NULL,
	confidence FLOAT NOT NULL,
	model_version VARCHAR(128) NOT NULL,
	evidence_codes JSON NOT NULL,
	reason TEXT NOT NULL,
	kept_item_ids JSON NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_dedup_issue_fingerprint UNIQUE (issue_id, fingerprint),
	FOREIGN KEY(issue_id) REFERENCES issues (id) ON DELETE CASCADE,
	FOREIGN KEY(master_item_id) REFERENCES brief_items (id) ON DELETE SET NULL
);

CREATE TABLE issue_highlights (
	id INTEGER NOT NULL AUTO_INCREMENT,
	issue_id INTEGER NOT NULL,
	item_id INTEGER NOT NULL,
	position INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_highlight_issue_item UNIQUE (issue_id, item_id),
	CONSTRAINT uq_highlight_issue_position UNIQUE (issue_id, position),
	FOREIGN KEY(issue_id) REFERENCES issues (id) ON DELETE CASCADE,
	FOREIGN KEY(item_id) REFERENCES brief_items (id) ON DELETE CASCADE
);

CREATE TABLE wechat_import_candidates (
	id INTEGER NOT NULL AUTO_INCREMENT,
	batch_id INTEGER NOT NULL,
	mp_name VARCHAR(255) NOT NULL,
	source_url VARCHAR(2000) NOT NULL,
	canonical_url VARCHAR(700) NOT NULL,
	status VARCHAR(32) NOT NULL,
	article_title TEXT NOT NULL,
	article_date VARCHAR(32) NOT NULL,
	raw_content TEXT NOT NULL,
	clean_content TEXT NOT NULL,
	generated_title TEXT NOT NULL,
	generated_content TEXT NOT NULL,
	decision VARCHAR(16) NOT NULL,
	ai4s_relevance FLOAT NOT NULL,
	foundation_model_only BOOL NOT NULL,
	judge_reason TEXT NOT NULL,
	judge_evidence JSON NOT NULL,
	selected BOOL NOT NULL,
	feishu_record_id VARCHAR(128) NOT NULL,
	brief_item_id INTEGER,
	error TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_wechat_batch_url UNIQUE (batch_id, canonical_url),
	FOREIGN KEY(batch_id) REFERENCES wechat_import_batches (id) ON DELETE CASCADE,
	FOREIGN KEY(brief_item_id) REFERENCES brief_items (id) ON DELETE SET NULL
);

CREATE TABLE dedup_members (
	id INTEGER NOT NULL AUTO_INCREMENT,
	group_id INTEGER NOT NULL,
	item_id INTEGER NOT NULL,
	`role` VARCHAR(20) NOT NULL,
	original_category VARCHAR(32) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_dedup_group_item UNIQUE (group_id, item_id),
	FOREIGN KEY(group_id) REFERENCES dedup_groups (id) ON DELETE CASCADE,
	FOREIGN KEY(item_id) REFERENCES brief_items (id) ON DELETE CASCADE
);

CREATE INDEX ix_embedding_runs_status ON embedding_runs (status);
CREATE INDEX ix_import_runs_issue_number ON import_runs (issue_number);
CREATE INDEX ix_import_runs_status ON import_runs (status);
CREATE UNIQUE INDEX ix_issues_number ON issues (number);
CREATE INDEX ix_issues_source_kind ON issues (source_kind);
CREATE INDEX ix_issues_status ON issues (status);
CREATE INDEX ix_brief_issue_category ON brief_items (issue_id, category);
CREATE INDEX ix_brief_items_category ON brief_items (category);
CREATE INDEX ix_brief_items_category_key ON brief_items (category_key);
CREATE INDEX ix_brief_items_dedup_excluded ON brief_items (dedup_excluded);
CREATE UNIQUE INDEX ix_brief_items_feishu_record_id ON brief_items (feishu_record_id);
CREATE INDEX ix_brief_items_is_active ON brief_items (is_active);
CREATE INDEX ix_brief_items_issue_id ON brief_items (issue_id);
CREATE INDEX ix_brief_items_manual_deleted ON brief_items (manual_deleted);
CREATE INDEX ix_brief_items_source_kind ON brief_items (source_kind);
CREATE INDEX ix_brief_items_submitted_at ON brief_items (submitted_at);
CREATE INDEX ix_dataip_industry ON dataip_records (industry(120));
CREATE INDEX ix_dataip_records_source_id ON dataip_records (source_id);
CREATE INDEX ix_dataip_registration ON dataip_records (registration_number(120));
CREATE INDEX ix_dataip_source_date ON dataip_records (source_id, registered_on);
CREATE INDEX ix_dataip_status ON dataip_records (status);
CREATE INDEX ix_dataip_runs_source_id ON dataip_runs (source_id);
CREATE INDEX ix_dataip_runs_status ON dataip_runs (status);
CREATE INDEX ix_dataip_source_details_source_id ON dataip_source_details (source_id);
CREATE INDEX ix_wechat_import_batches_issue_id ON wechat_import_batches (issue_id);
CREATE INDEX ix_wechat_import_batches_status ON wechat_import_batches (status);
CREATE INDEX ix_attachments_is_deleted ON attachments (is_deleted);
CREATE INDEX ix_attachments_item_id ON attachments (item_id);
CREATE INDEX ix_brief_item_embeddings_content_hash ON brief_item_embeddings (content_hash);
CREATE UNIQUE INDEX ix_brief_item_embeddings_item_id ON brief_item_embeddings (item_id);
CREATE INDEX ix_brief_item_embeddings_status ON brief_item_embeddings (status);
CREATE INDEX ix_brief_item_embeddings_title_hash ON brief_item_embeddings (title_hash);
CREATE INDEX ix_dataip_details_record_id ON dataip_details (record_id);
CREATE INDEX ix_dedup_groups_issue_id ON dedup_groups (issue_id);
CREATE INDEX ix_dedup_groups_status ON dedup_groups (status);
CREATE INDEX ix_issue_highlights_issue_id ON issue_highlights (issue_id);
CREATE INDEX ix_issue_highlights_item_id ON issue_highlights (item_id);
CREATE INDEX ix_wechat_import_candidates_batch_id ON wechat_import_candidates (batch_id);
CREATE INDEX ix_wechat_import_candidates_canonical_url ON wechat_import_candidates (canonical_url);
CREATE INDEX ix_wechat_import_candidates_feishu_record_id ON wechat_import_candidates (feishu_record_id);
CREATE INDEX ix_wechat_import_candidates_status ON wechat_import_candidates (status);
CREATE INDEX ix_dedup_members_group_id ON dedup_members (group_id);
CREATE INDEX ix_dedup_members_item_id ON dedup_members (item_id);

-- MCP settings, audit records, and per-key workspace state.

CREATE TABLE mcp_audit_logs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	token_id INTEGER,
	owner_name VARCHAR(128) NOT NULL,
	method VARCHAR(64) NOT NULL,
	tool_name VARCHAR(128) NOT NULL,
	args_summary TEXT NOT NULL,
	status VARCHAR(24) NOT NULL,
	duration_ms INTEGER NOT NULL,
	client_ip VARCHAR(64) NOT NULL,
	error_message TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id)
);

CREATE INDEX ix_mcp_audit_logs_created_at ON mcp_audit_logs (created_at);

CREATE INDEX ix_mcp_audit_logs_status ON mcp_audit_logs (status);

CREATE INDEX ix_mcp_audit_logs_token_id ON mcp_audit_logs (token_id);

CREATE INDEX ix_mcp_audit_logs_tool_name ON mcp_audit_logs (tool_name);

CREATE TABLE mcp_settings (
	id INTEGER NOT NULL,
	self_service_enabled BOOL NOT NULL,
	passcode_hash VARCHAR(255) NOT NULL,
	rate_limit_per_min INTEGER NOT NULL,
	public_endpoint_url VARCHAR(500) NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id)
);

CREATE TABLE mcp_sql_bookmarks (
	id INTEGER NOT NULL AUTO_INCREMENT,
	token_id INTEGER NOT NULL,
	name VARCHAR(128) NOT NULL,
	sql_text TEXT NOT NULL,
	description VARCHAR(500) NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id)
);

CREATE INDEX ix_mcp_sql_bookmarks_created_at ON mcp_sql_bookmarks (created_at);

CREATE INDEX ix_mcp_sql_bookmarks_token_id ON mcp_sql_bookmarks (token_id);

CREATE TABLE mcp_tokens (
	id INTEGER NOT NULL AUTO_INCREMENT,
	token_hash VARCHAR(64) NOT NULL,
	token_prefix VARCHAR(24) NOT NULL,
	owner_name VARCHAR(128) NOT NULL,
	note VARCHAR(255) NOT NULL,
	source VARCHAR(24) NOT NULL,
	status VARCHAR(20) NOT NULL,
	call_count INTEGER NOT NULL,
	last_used_at DATETIME,
	created_ip VARCHAR(64) NOT NULL,
	created_at DATETIME NOT NULL,
	revoked_at DATETIME,
	PRIMARY KEY (id)
);

CREATE INDEX ix_mcp_tokens_owner_name ON mcp_tokens (owner_name);

CREATE INDEX ix_mcp_tokens_status ON mcp_tokens (status);

CREATE UNIQUE INDEX ix_mcp_tokens_token_hash ON mcp_tokens (token_hash);

CREATE TABLE mcp_user_bookmarks (
	id INTEGER NOT NULL AUTO_INCREMENT,
	token_id INTEGER NOT NULL,
	item_type VARCHAR(24) NOT NULL,
	ref_id INTEGER NOT NULL,
	title VARCHAR(500) NOT NULL,
	subtitle VARCHAR(500) NOT NULL,
	meta_json TEXT NOT NULL,
	note VARCHAR(500) NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_mcp_bookmark_token_item UNIQUE (token_id, item_type, ref_id)
);

CREATE INDEX ix_mcp_user_bookmarks_created_at ON mcp_user_bookmarks (created_at);

CREATE INDEX ix_mcp_user_bookmarks_item_type ON mcp_user_bookmarks (item_type);

CREATE INDEX ix_mcp_user_bookmarks_token_id ON mcp_user_bookmarks (token_id);
