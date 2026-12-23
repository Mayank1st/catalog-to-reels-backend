"""The first tables. The same as the ones earlier versions of the app made by hand, so those databases carry on from here."""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table("ai_calls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("idem_key", sa.String(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer()),
        sa.Column("shot_id", sa.Integer()),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("provider_job_id", sa.String()),
        sa.Column("result_url", sa.String()),
        sa.Column("unit", sa.String(), nullable=False),
        sa.Column("units", sa.Float(), nullable=False),
        sa.Column("tokens", sa.Integer()),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("started_at", sa.String(), nullable=False),
        sa.Column("ended_at", sa.String()),
        sa.Column("result", sa.JSON(none_as_null=True)),
        sa.Column("error", sa.String()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idem_key")
    )
    op.create_index("calls_by_model", "ai_calls", ["model", "started_at"])
    op.create_table("brands",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_table("batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("idem_key", sa.String(), nullable=False),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("run", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("error", sa.String()),
        sa.Column("started_at", sa.String(), nullable=False),
        sa.Column("finished_at", sa.String()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("brand_id", "idem_key")
    )
    op.create_index("one_running_batch", "batches", ["brand_id"], unique=True, sqlite_where=sa.text("state NOT IN ('review', 'failed')"))
    op.create_table("imports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column("finished_at", sa.String()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("brand_id"),
        sqlite_autoincrement=True
    )
    op.create_table("products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("price", sa.String(), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("tags", sa.String(), nullable=False),
        sa.Column("published_at", sa.String(), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False),
        sa.Column("photo_path", sa.String(), nullable=False),
        sa.Column("photo_hash", sa.String(), nullable=False),
        sa.Column("photo_size", sa.String(), nullable=False),
        sa.Column("cutout_path", sa.String()),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("brand_id", "source_id")
    )
    op.create_table("users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username")
    )
    op.create_table("reels",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("error", sa.String()),
        sa.Column("redoing", sa.Boolean(), nullable=False),
        sa.Column("file_path", sa.String()),
        sa.Column("file_version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("batch_id", "product_id")
    )
    op.create_table("shots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("reel_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("on_screen_text", sa.String(), nullable=False),
        sa.Column("voice_over", sa.String(), nullable=False),
        sa.Column("motion_prompt", sa.String(), nullable=False),
        sa.Column("cheap_motion", sa.String(), nullable=False),
        sa.Column("motion_value", sa.Integer()),
        sa.Column("drift_risk", sa.Integer()),
        sa.Column("want", sa.String()),
        sa.Column("decision", sa.String()),
        sa.Column("decision_reason", sa.String()),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("retry_at", sa.String()),
        sa.Column("note", sa.String()),
        sa.Column("comment", sa.String()),
        sa.Column("clip_no", sa.Integer(), nullable=False),
        sa.Column("clip_path", sa.String()),
        sa.Column("voice_path", sa.String()),
        sa.Column("words", sa.JSON(none_as_null=True)),
        sa.ForeignKeyConstraint(["reel_id"], ["reels.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reel_id", "position", "version")
    )
    op.create_table("critic_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("shot_id", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("clip_kind", sa.String(), nullable=False),
        sa.Column("verdict", sa.String()),
        sa.Column("shape_ok", sa.Boolean()),
        sa.Column("colour_ok", sa.Boolean()),
        sa.Column("logo_text_ok", sa.Boolean()),
        sa.Column("added_objects", sa.JSON(), nullable=False),
        sa.Column("issue", sa.String()),
        sa.Column("frames", sa.JSON(), nullable=False),
        sa.Column("checked_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["shot_id"], ["shots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shot_id", "attempt")
    )


def downgrade() -> None:
    op.drop_table("critic_results")
    op.drop_table("shots")
    op.drop_table("reels")
    op.drop_table("users")
    op.drop_table("products")
    op.drop_table("imports")
    op.drop_table("batches")
    op.drop_table("brands")
    op.drop_table("ai_calls")
