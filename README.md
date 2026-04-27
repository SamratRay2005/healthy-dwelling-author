# Author Portal (Standalone)

This is a separate website for admins and authors, built outside `om`, but connected to the same PostgreSQL database.

## Features

- Admin + author login system
- First-time admin bootstrap (`/setup-admin`)
- Invite code controlled signup (`/signup-code` then `/signup`)
- Admin powers:
  - Generate or revoke one-time invite codes
  - Delete any article
  - Delete authors and linked portal users
- Author workflow:
  - Quick dashboard
  - Draft/publish editor
  - Tag and category support
- AI assistance while writing:
  - Live Groq validation + suggestions in right sidebar
  - Writing stats, autosave, and live markdown preview
  - Optional web and research-paper context lookup for better factual suggestions
  - Agentic flow: claim extraction -> evidence retrieval -> fact-check scoring -> recommendations
  - Suggestions refresh while typing

## Folder

```
author_portal/
  app.py
  config.py
  db.py
  models.py
  requirements.txt
  database/schema_author_portal.sql
  services/groq_service.py
  templates/
  static/
```

## Setup

1. Create env and install dependencies:

```bash
cd author_portal
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Create `.env` in project root:

```bash
DATABASE_URL='your-db-url'
PORTAL_SECRET_KEY='change-this'
DEBUG='False'
ARTICLES_PER_PAGE='12'
AI_SUGGESTION_INTERVAL_SECONDS='2'
SIGNUP_CODE_PREFIX='AUTH'
GROQ_API='your-groq-api-key'
GROQ_MODEL='llama-3.3-70b-versatile'
ENABLE_NETSEARCH='true'
NETSEARCH_MAX_SNIPPETS='3'
ENABLE_RESEARCH_FACTCHECK='true'
RESEARCH_MAX_CLAIMS='3'
RESEARCH_MAX_PAPERS_PER_CLAIM='3'
RESEARCH_CACHE_SECONDS='45'
```

3. Apply extra schema:

```bash
psql "$DATABASE_URL" -f database/schema_author_portal.sql
```

4. Run:

```bash
python app.py
```

Portal runs on `http://localhost:5002`.

## Notes

- Existing blog app in `om/` is untouched.
- This portal reads/writes existing `articles/authors/categories/tags` tables.
- New portal-specific tables: `portal_users`, `signup_invite_codes`.
