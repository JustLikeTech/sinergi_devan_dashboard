"""Alembic environment. Migrations run as the owner role (BSD 6), never as sawahku_app.

`alembic upgrade head` uses OWNER_DATABASE_URL; `alembic -x db=test upgrade head` uses
OWNER_TEST_DATABASE_URL. Both come from backend/.env via app.config, not from alembic.ini.
"""

from logging.config import fileConfig

from alembic import context
from geoalchemy2.alembic_helpers import include_object, render_item, writer
from sqlalchemy import create_engine

import app.models  # noqa: F401  registers every table on Base.metadata
from app.config import get_settings
from app.db import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

settings = get_settings()
use_test_db = context.get_x_argument(as_dictionary=True).get("db") == "test"
url = settings.owner_test_database_url if use_test_db else settings.owner_database_url
if not url:
    raise RuntimeError("OWNER_TEST_DATABASE_URL is not set" if use_test_db
                       else "OWNER_DATABASE_URL is not set")

options = dict(target_metadata=Base.metadata, include_object=include_object,
               process_revision_directives=writer, render_item=render_item)

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
