from alembic import context

from flowdesk.identity_schema import metadata

context.configure(
    connection=context.config.attributes["connection"],
    target_metadata=metadata,
    include_schemas=True,
    version_table_schema="flowdesk_meta",
)
with context.begin_transaction():
    context.run_migrations()
