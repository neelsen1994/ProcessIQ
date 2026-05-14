"""Pydantic models for all DB-onboarding API contracts."""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


# ─── DB connection ─────────────────────────────────────────────────────────────

class DBConnectRequest(BaseModel):
    host: str
    port: int = 5432
    db_name: str
    user: str
    password: str
    db_engine: str = "postgres"         # "postgres" | "firebird"
    fb_container: Optional[str] = None  # Docker container name for Firebird


class DBConnectResponse(BaseModel):
    success: bool
    message: str
    server_version: Optional[str] = None


# ─── Schema introspection ──────────────────────────────────────────────────────

class ColumnMeta(BaseModel):
    name: str
    data_type: str
    udt_name: str
    nullable: bool
    default: Optional[str] = None
    char_max_len: Optional[int] = None
    numeric_precision: Optional[int] = None
    numeric_scale: Optional[int] = None
    datetime_precision: Optional[int] = None


class ForeignKey(BaseModel):
    constraint: str
    column: str
    ref_schema: str
    ref_table: str
    ref_column: str


class UniqueConstraint(BaseModel):
    constraint: str
    columns: List[str]


class Index(BaseModel):
    name: str
    columns: List[str]


class TableInfo(BaseModel):
    schema_name: str = Field(alias="schema")
    table: str
    row_count: int
    columns: List[str]
    columns_meta: List[ColumnMeta]
    primary_key: List[str]
    foreign_keys: List[ForeignKey]
    unique_constraints: List[UniqueConstraint]
    indexes: List[Index]
    sample: Optional[Dict[str, Any]] = None

    model_config = {"populate_by_name": True}


class IntrospectResponse(BaseModel):
    run_id: str
    table_count: int
    tables: List[TableInfo]
    artifact_path: Optional[str] = None


# ─── Relationship inference ────────────────────────────────────────────────────

class RelationshipEdge(BaseModel):
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    type: str  # declared_fk | inferred_name_match | inferred_pattern_match | inferred_data_match
    confidence: float
    evidence: Dict[str, Any]


class RelationshipGraph(BaseModel):
    run_id: str
    nodes: List[str]
    edges: List[RelationshipEdge]
    artifact_path: Optional[str] = None


# ─── Table descriptions ────────────────────────────────────────────────────────

class KeyColumn(BaseModel):
    name: str
    role: str
    meaning: str


class TimeColumn(BaseModel):
    name: str
    meaning: str


class StatusColumn(BaseModel):
    name: str
    meaning: str


class ActivityEvent(BaseModel):
    activity_name: str
    timestamp_column: Optional[str] = None
    trigger: str  # row | timestamp_column | status_change


class TableDescription(BaseModel):
    _table: str = ""
    table_purpose: str = ""
    business_entity: str = ""
    confidence: float = 0.0
    key_columns: List[KeyColumn] = []
    time_columns: List[TimeColumn] = []
    status_columns: List[StatusColumn] = []
    suggested_activity_events: List[ActivityEvent] = []
    synonyms: List[str] = []
    notes: List[str] = []
    error: Optional[str] = None


class TableDescriptionResponse(BaseModel):
    run_id: str
    table_count: int
    descriptions: List[Dict[str, Any]]
    artifact_path: Optional[str] = None


# ─── Event-log recipes ─────────────────────────────────────────────────────────

class EventLogRecipe(BaseModel):
    table: str
    case_id_column: str
    activity_column: Optional[str] = None
    activity_label: Optional[str] = None  # static label if no activity column
    timestamp_column: str
    resource_column: Optional[str] = None
    completed_cases_filter: Optional[Dict[str, Any]] = None
    confidence: float
    notes: List[str] = []


class EventLogRecipeResponse(BaseModel):
    run_id: str
    recipes: List[EventLogRecipe]
    artifact_path: Optional[str] = None


# ─── BI metadata ──────────────────────────────────────────────────────────────

class BIMeasure(BaseModel):
    column: str
    table: str
    label: str
    aggregation_hint: str  # sum | avg | count | max | min


class BIDimension(BaseModel):
    column: str
    table: str
    label: str
    type: str  # categorical | date | id


class BIMetadata(BaseModel):
    run_id: str
    measures: List[BIMeasure]
    dimensions: List[BIDimension]
    date_columns: List[Dict[str, str]]
    artifact_path: Optional[str] = None


# ─── Preprocessing run status ─────────────────────────────────────────────────

class PreprocessingRunRequest(BaseModel):
    db_host: Optional[str] = None
    db_port: Optional[int] = None
    db_name: Optional[str] = None
    db_user: Optional[str] = None
    db_password: Optional[str] = None
    db_engine: str = "postgres"          # "postgres" | "firebird"
    fb_container: Optional[str] = None   # Docker container name for Firebird
    run_relationship_inference: bool = True
    relationship_mode: str = "inferred"  # "declared_only" | "inferred" | "validated"
    run_table_descriptions: bool = True
    run_recipes: bool = True
    run_bi_metadata: bool = True
    ollama_model: Optional[str] = None


class PreprocessingRunStatus(BaseModel):
    run_id: str
    status: str  # running | completed | failed
    steps_completed: List[str]
    artifact_dir: str
    error: Optional[str] = None
