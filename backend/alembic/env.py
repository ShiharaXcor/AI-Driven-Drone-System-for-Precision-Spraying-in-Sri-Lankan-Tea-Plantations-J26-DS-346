"""Alembic environment: connects migrations to our database and models."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from src.config import DATABASE_URL
from src.database import Base

# Import every models module here so autogenerate can see all tables.
import src.common.missions.models  # noqa: F401
import src.components.c1_spray_detection.models  # noqa: F401
import src.components.c1_spray_detection.gis.models  # noqa: F401

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
def include_object(obj, name, type_, reflected, compare_to):
    """Only look at OUR tables (the ones defined in our models).

    The PostGIS Docker image also installs extra extensions (tiger geocoder,
    topology) with dozens of their own tables. Without this filter, autogenerate
    would try to DROP all of them.
    """
    if type_ == "table":
        return name in target_metadata.tables
    table = getattr(obj, "table", None)          # indexes, columns, constraints
    if table is not None:
        return table.name in target_metadata.tables
    return True


def run_migrations_offline() -> None:
    context.configure(url=DATABASE_URL, target_metadata=target_metadata,
                      literal_binds=True, include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()