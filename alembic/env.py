import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# Import settings and models for metadata discovery
from app.core.config.settings import settings
from app.shared.models.base import Base

# Make sure to import all models so SQLAlchemy registers them on Base.metadata
from app.modules.admin.models import AdminAuditLog, AdminUser  # noqa: F401
from app.modules.auth.models import RefreshToken  # noqa: F401
from app.modules.chat.models import (  # noqa: F401
    Conversation,
    ConversationParticipant,
    Message,
)
from app.modules.comments.models import Comment  # noqa: F401
from app.modules.likes.models import PostLike  # noqa: F401
from app.modules.moderation.models import Block, Report  # noqa: F401
from app.modules.notifications.models import DeviceToken  # noqa: F401
from app.modules.posts.models import Post, PostMedia  # noqa: F401
from app.modules.saves.models import PostSave  # noqa: F401
from app.modules.users.models import User  # noqa: F401

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the target metadata for autogenerate support
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = settings.DATABASE_URL
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    # Overwrite the database URL from settings dynamically
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = settings.DATABASE_URL

    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
