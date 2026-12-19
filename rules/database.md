---
paths:
  - "**/drizzle/**"
  - "**/drizzle.config.*"
  - "**/*.sql"
  - "**/db/schema*"
---

# Database and migrations

- A generated migration is output. Change the schema and generate the migration with the script of the repo. Do not edit the generated files by hand.
- Run migrations and seeds only against a local database. If `DATABASE_URL` points to a remote host, ask me before you run them.
