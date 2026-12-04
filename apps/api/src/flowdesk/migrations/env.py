from alembic import context

from flowdesk.identity_schema import metadata as identity_metadata
from flowdesk.support_schema import metadata as support_metadata

context.configure(
    connection=context.config.attributes["connection"],
    target_metadata=[identity_metadata, support_metadata],
    include_schemas=True,
    version_table_schema="flowdesk_meta",
)
with context.begin_transaction():
    context.run_migrations()
