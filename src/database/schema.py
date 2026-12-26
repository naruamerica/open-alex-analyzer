"""SQLite database schema definition and initialization."""

from __future__ import annotations

from pathlib import Path

from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS countries (
    country_code TEXT PRIMARY KEY,
    country_name TEXT,
    region TEXT
);

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    issn_l TEXT,
    issn_json TEXT,
    type TEXT,
    host_organization_name TEXT,
    is_oa INTEGER,
    works_count INTEGER,
    cited_by_count INTEGER,
    fetched_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS topics (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    subfield_id TEXT,
    subfield_name TEXT,
    field_id TEXT,
    field_name TEXT,
    domain_id TEXT,
    domain_name TEXT,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS institutions (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    ror TEXT,
    country_code TEXT,
    type TEXT,
    works_count INTEGER,
    cited_by_count INTEGER,
    fetched_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS authors (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    orcid TEXT,
    works_count INTEGER,
    cited_by_count INTEGER,
    h_index INTEGER,
    last_known_institution_id TEXT,
    fetched_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS works (
    id TEXT PRIMARY KEY,
    doi TEXT,
    title TEXT,
    publication_year INTEGER,
    publication_date TEXT,
    type TEXT,
    cited_by_count INTEGER DEFAULT 0,
    fwci REAL,
    citation_normalized_percentile REAL,
    is_in_top_1_percent INTEGER,
    is_in_top_10_percent INTEGER,
    is_oa INTEGER,
    oa_status TEXT,
    oa_url TEXT,
    primary_source_id TEXT,
    primary_topic_id TEXT,
    abstract_text TEXT,
    language TEXT,
    counts_by_year_json TEXT,
    keywords_json TEXT,
    data_source TEXT NOT NULL DEFAULT 'openalex',
    fetched_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    raw_json TEXT,
    FOREIGN KEY (primary_source_id) REFERENCES sources(id) ON DELETE SET NULL,
    FOREIGN KEY (primary_topic_id) REFERENCES topics(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS work_authorships (
    work_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    author_order INTEGER NOT NULL,
    author_position TEXT,
    is_corresponding INTEGER,
    raw_affiliation TEXT,
    institution_ids_json TEXT,
    country_codes_json TEXT,
    PRIMARY KEY (work_id, author_id, author_order),
    FOREIGN KEY (work_id) REFERENCES works(id) ON DELETE CASCADE,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS work_institutions (
    work_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    institution_id TEXT NOT NULL,
    country_code TEXT,
    PRIMARY KEY (work_id, author_id, institution_id),
    FOREIGN KEY (work_id) REFERENCES works(id) ON DELETE CASCADE,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE,
    FOREIGN KEY (institution_id) REFERENCES institutions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS work_topics (
    work_id TEXT NOT NULL,
    topic_id TEXT NOT NULL,
    score REAL,
    is_primary INTEGER DEFAULT 0,
    PRIMARY KEY (work_id, topic_id),
    FOREIGN KEY (work_id) REFERENCES works(id) ON DELETE CASCADE,
    FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS citations (
    citing_work_id TEXT NOT NULL,
    cited_work_id TEXT NOT NULL,
    citing_source_id TEXT,
    cited_source_id TEXT,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (citing_work_id, cited_work_id)
);

CREATE TABLE IF NOT EXISTS search_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query_label TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'openalex',
    query_params_json TEXT NOT NULL,
    total_hits INTEGER DEFAULT 0,
    fetched_count INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    error_message TEXT,
    executed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS journal_registry (
    source_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    issn_l TEXT,
    role TEXT NOT NULL DEFAULT 'watch',
    group_name TEXT,
    notes TEXT,
    added_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS keyword_registry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword TEXT NOT NULL UNIQUE,
    category TEXT,
    filter_params_json TEXT,
    alert_enabled INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS citation_snapshots (
    work_id TEXT NOT NULL,
    snapshot_date TEXT NOT NULL,
    cited_by_count INTEGER NOT NULL,
    fwci REAL,
    PRIMARY KEY (work_id, snapshot_date),
    FOREIGN KEY (work_id) REFERENCES works(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS data_acquisition_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data_source TEXT NOT NULL DEFAULT 'openalex',
    endpoint TEXT NOT NULL,
    query_params_json TEXT,
    status TEXT NOT NULL,
    http_status INTEGER,
    fetched_count INTEGER DEFAULT 0,
    credits_used INTEGER,
    error_message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_cache (
    cache_key TEXT PRIMARY KEY,
    endpoint TEXT NOT NULL,
    params_json TEXT NOT NULL,
    response_json TEXT NOT NULL,
    http_status INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_works_pub_year ON works(publication_year);
CREATE INDEX IF NOT EXISTS idx_works_cited_by ON works(cited_by_count DESC);
CREATE INDEX IF NOT EXISTS idx_works_source ON works(primary_source_id);
CREATE INDEX IF NOT EXISTS idx_works_topic ON works(primary_topic_id);
CREATE INDEX IF NOT EXISTS idx_work_authorships_author ON work_authorships(author_id);
CREATE INDEX IF NOT EXISTS idx_work_institutions_inst ON work_institutions(institution_id);
CREATE INDEX IF NOT EXISTS idx_work_institutions_country ON work_institutions(country_code);
CREATE INDEX IF NOT EXISTS idx_work_topics_topic ON work_topics(topic_id);
CREATE INDEX IF NOT EXISTS idx_citations_cited ON citations(cited_work_id);
CREATE INDEX IF NOT EXISTS idx_api_cache_expires ON api_cache(expires_at);
"""


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Create all tables and indexes if they do not already exist."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
