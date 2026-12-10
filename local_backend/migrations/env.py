from alembic import context

conn = context.config.attributes["connection"]
context.configure(connection=conn)
with context.begin_transaction():
    context.run_migrations()
