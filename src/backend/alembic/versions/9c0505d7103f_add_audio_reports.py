"""Add audio_reports: students' reports of a problem with a clue recording or feedback phrase

Revision ID: 9c0505d7103f
Revises: 4da36b03f268
Create Date: 2026-12-04 22:06:43.412213
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c0505d7103f"
down_revision: str | None = "4da36b03f268"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audio_reports",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("session_location_id", sa.Uuid(), nullable=False),
        sa.Column("audio_asset_id", sa.Uuid(), nullable=True),
        sa.Column("feedback_code", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'resolved') = (resolved_at IS NOT NULL)"
            " AND (status = 'resolved') = (resolved_by IS NOT NULL)",
            name=op.f("ck_audio_reports_resolved_matches_status"),
        ),
        sa.CheckConstraint(
            r"char_length(note) <= 200 AND note ~ '\S'", name=op.f("ck_audio_reports_note")
        ),
        sa.CheckConstraint(
            "feedback_code IN ('NAV_START', 'NAV_GETTING_CLOSER', 'NAV_GETTING_FARTHER',"
            " 'NAV_KEEP_GOING', 'NAV_VERY_CLOSE', 'NAV_ARRIVED', 'NAV_GPS_WEAK', 'VERIFY_START',"
            " 'VERIFY_SUCCESS', 'VERIFY_UNCLEAR', 'VERIFY_NO_MATCH', 'VERIFY_EXHAUSTED',"
            " 'SESSION_COMPLETE')",
            name=op.f("ck_audio_reports_feedback_code"),
        ),
        sa.CheckConstraint(
            "language IN ('ja', 'zh', 'fr', 'de', 'ko', 'es')",
            name=op.f("ck_audio_reports_language"),
        ),
        sa.CheckConstraint(
            "reason IN ('cannot_hear', 'wrong_content', 'does_not_play', 'other')",
            name=op.f("ck_audio_reports_reason"),
        ),
        sa.CheckConstraint("status IN ('open', 'resolved')", name=op.f("ck_audio_reports_status")),
        sa.CheckConstraint(
            "num_nonnulls(audio_asset_id, feedback_code) = 1",
            name=op.f("ck_audio_reports_one_clip"),
        ),
        sa.ForeignKeyConstraint(
            ["audio_asset_id"],
            ["audio_assets.id"],
            name=op.f("fk_audio_reports_audio_asset_id_audio_assets"),
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"], ["users.id"], name=op.f("fk_audio_reports_resolved_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["session_location_id"],
            ["session_locations.id"],
            name=op.f("fk_audio_reports_session_location_id_session_locations"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_audio_reports_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audio_reports")),
        # NULLS NOT DISTINCT, so two reports of the same phrase (null audio_asset_id) or of the
        # same recording (null feedback_code) on the same day still collide
        sa.UniqueConstraint(
            "user_id",
            "audio_asset_id",
            "feedback_code",
            "language",
            "report_date",
            name=op.f("uq_audio_reports_one_per_day"),
            postgresql_nulls_not_distinct=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("audio_reports")
