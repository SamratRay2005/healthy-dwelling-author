import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "sqlite:///author_portal.db",
)

SECRET_KEY = os.environ.get("PORTAL_SECRET_KEY", os.environ.get("SECRET_KEY", "dev-only-change-me"))
DEBUG = os.environ.get("DEBUG", "False").lower() == "true"
ARTICLES_PER_PAGE = max(int(os.environ.get("ARTICLES_PER_PAGE", "12")), 1)
SIGNUP_CODE_PREFIX = os.environ.get("SIGNUP_CODE_PREFIX", "AUTH")

# AI settings
GROQ_API_KEY = os.environ.get("GROQ_API", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
ENABLE_NETSEARCH = os.environ.get("ENABLE_NETSEARCH", "true").lower() == "true"
NETSEARCH_MAX_SNIPPETS = max(int(os.environ.get("NETSEARCH_MAX_SNIPPETS", "3")), 1)
ENABLE_RESEARCH_FACTCHECK = os.environ.get("ENABLE_RESEARCH_FACTCHECK", "true").lower() == "true"
RESEARCH_MAX_CLAIMS = max(int(os.environ.get("RESEARCH_MAX_CLAIMS", "3")), 1)
RESEARCH_MAX_PAPERS_PER_CLAIM = max(int(os.environ.get("RESEARCH_MAX_PAPERS_PER_CLAIM", "3")), 1)
RESEARCH_CACHE_SECONDS = max(int(os.environ.get("RESEARCH_CACHE_SECONDS", "45")), 5)
AI_SUGGESTION_INTERVAL_SECONDS = min(max(int(os.environ.get("AI_SUGGESTION_INTERVAL_SECONDS", "2")), 1), 15)
