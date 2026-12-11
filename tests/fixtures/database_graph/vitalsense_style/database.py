import os

from sqlalchemy import create_engine, text
from backend.app.models.models import Base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./vitalsense.db")
engine = create_engine(DATABASE_URL)
Base.metadata.create_all(bind=engine)


def _ensure_table_columns(engine_obj, table_name, columns):
    with engine_obj.begin() as connection:
        for column_name, column_type in columns.items():
            connection.execute(
                text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}")
            )


for table_name, columns in {
    "sessions": {
        "ai_summary": "TEXT",
        "status": "VARCHAR(32)",
        "session_phase": "VARCHAR(32)",
        "duration_limit_sec": "INTEGER",
        "metrics_json": "TEXT",
        "affect_state": "VARCHAR(64)",
        "session_quality": "REAL",
        "wellness_score": "REAL",
        "report_generated": "BOOLEAN",
    },
    "patient_profiles": {
        "allergies": "TEXT",
        "medical_history": "TEXT",
        "medications": "TEXT",
        "blood_group": "VARCHAR(8)",
        "smoking_status": "VARCHAR(32)",
        "alcohol_consumption": "VARCHAR(32)",
        "sleep_quality": "VARCHAR(32)",
        "exercise_frequency": "VARCHAR(32)",
        "stress_level": "VARCHAR(32)",
        "emergency_contact": "VARCHAR(128)",
        "cardiac_conditions": "TEXT",
        "respiratory_conditions": "TEXT",
        "stress_anxiety_history": "TEXT",
        "resting_bpm": "REAL",
        "activity_level": "VARCHAR(64)",
    },
    "predictions": {
        "respiratory_rate": "REAL",
        "hrv_ms": "REAL",
        "stress_score": "REAL",
        "signal_quality": "REAL",
        "health_score": "REAL",
        "ai_insight": "TEXT",
    },
}.items():
    _ensure_table_columns(engine, table_name, columns)


def init_db():
    _ensure_table_columns(engine, "sessions", {"ai_summary": "TEXT"})
