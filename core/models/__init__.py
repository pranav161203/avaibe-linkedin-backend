"""Database models, one module per area. Everything is re-exported here, so code (and the migrations)
import from core.models as before: `from core.models import Post`.

Related lists used by the analytics code (post.snapshots, post.audience) are loaded with
Prefetch(..., to_attr=...) in apps.analytics.services.performance.posts_queryset(), so the analysis code can
treat them as plain lists. The reverse managers themselves are named *_items.

Adding a model: put it in the module for its area (or a new one), add it to the imports below, then run
makemigrations. The app label stays "core", so table names don't change when a model moves between modules.
"""

from core.models.accounts import (
    Account,
    AccountDoc,
    PageAudience,
    PageDaily,
)
from core.models.ai import AIRun
from core.models.auth_tokens import AuthFlow, AuthSession, Invitation, PasswordReset, RateEvent, RefreshToken, SignupRequest
from core.models.companies import Company, CompanySetting
from core.models.knowledge import KnowledgeChunk, KnowledgeSource
from core.models.leads import Lead
from core.models.linkedin import LinkedInName, PageConnection, SyncRun
from core.models.news import NewsArticle, NewsFetch
from core.models.posts import (
    REF_PREFIX,
    Counter,
    Post,
    PostAudience,
    Snapshot,
    assign_missing_refs,
    next_post_ref,
)
from core.models.publishing import PlannedPost
from core.models.suggestions import SuggestionDecision, SuggestionRecord, SuggestionSeen
from core.models.users import User, UserManager

__all__ = [
    "REF_PREFIX",
    "AIRun",
    "Account",
    "AccountDoc",
    "AuthFlow",
    "AuthSession",
    "Company",
    "CompanySetting",
    "Counter",
    "Invitation",
    "KnowledgeChunk",
    "KnowledgeSource",
    "Lead",
    "LinkedInName",
    "NewsArticle",
    "NewsFetch",
    "PasswordReset",
    "RateEvent",
    "SignupRequest",
    "PageAudience",
    "PageConnection",
    "PageDaily",
    "PlannedPost",
    "Post",
    "PostAudience",
    "RefreshToken",
    "Snapshot",
    "SuggestionDecision",
    "SuggestionRecord",
    "SuggestionSeen",
    "SyncRun",
    "User",
    "UserManager",
    "assign_missing_refs",
    "next_post_ref",
]
