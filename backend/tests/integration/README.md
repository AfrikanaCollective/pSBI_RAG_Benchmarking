# Integration tests (real Postgres)

Skipped unless `TEST_DATABASE_URL` is set. They need a database created by
`deploy/postgres/init/` and migrated with `alembic upgrade head`, and connect
as the restricted app role. Each run uses fresh random patient keys, so they
can share a dev database, but never point them at a study database.

```bash
docker run -d --rm --name psbi-pg-test -p 127.0.0.1:55432:5432 \
  -e POSTGRES_DB=psbi_rag -e POSTGRES_USER=psbi_admin -e POSTGRES_PASSWORD=adminpw \
  -e POSTGRES_APP_PASSWORD=apppw \
  -v "$PWD/../deploy/postgres/init:/docker-entrypoint-initdb.d:ro" postgres:16-alpine
ALEMBIC_DATABASE_URL=postgresql+psycopg://psbi_admin:adminpw@127.0.0.1:55432/psbi_rag \
  alembic upgrade head
TEST_DATABASE_URL=postgresql+psycopg://psbi_app:apppw@127.0.0.1:55432/psbi_rag pytest tests/integration
```
