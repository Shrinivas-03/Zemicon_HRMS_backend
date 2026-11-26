from alembic import context
from sqlalchemy import create_engine, pool
from app.core.config import get_settings
from app.db.base import Base
import app.models  # noqa: F401

config = context.config
target_metadata = Base.metadata
settings = get_settings()
url = settings.database_url
if not url:
    raise RuntimeError('DATABASE_URL is required for migrations')
url = url.replace('postgresql://', 'postgresql+psycopg://', 1)

if context.is_offline_mode():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True, dialect_opts={'paramstyle': 'named'})
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
