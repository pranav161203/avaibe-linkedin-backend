"""The structure rules from AGENTS.md and docs/ARCHITECTURE.md, checked on every test run (and in CI).

If one fails, move the code to the right place instead of loosening the rule. A service that needs an HTTP status
raises its own error and the view turns it into one; an integration that needs data gets it passed in.
"""

import ast
import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[1]

# Production code: everything except tests, migrations and dev_tools
PRODUCTION = ("apps", "common", "services", "core", "config")

# Import rules (file glob, forbidden module pattern, why). The layers, top to bottom:
#   urls -> views -> serializers -> services -> linkedin_client, ai.claude, ai.openrouter, services/ -> core.models -> common
FORBIDDEN = [
    ("common/**/*.py", r"^(apps|core|services)(\.|$)", "common/ is the bottom layer: it imports no app, model or service"),
    ("common/constants/*.py", r"^common\.(?!constants)", "constants are plain values: they import nothing from the app"),
    ("services/**/*.py", r"^(apps|core)(\.|$)", "outside services (email) get their data passed in"),
    ("apps/linkedin_client/*.py", r"^apps\.(?!linkedin_client)|^core\.models", "the LinkedIn gateway gets its data passed in"),
    ("apps/ai/claude.py", r"^apps\.|^core\.models", "the Claude client gets its data passed in"),
    ("apps/ai/openrouter.py", r"^apps\.|^core\.models", "the OpenRouter client gets its data passed in"),
    ("apps/accounts/microsoft.py", r"^apps\.|^core\.models", "the Microsoft client gets its data passed in"),
    ("core/**/*.py", r"^apps\.|^services\.", "models import no app code"),
    ("apps/*/services.py", r"\.(views|urls)(\.|$)|^apps\.accounts\.auth", "services don't see requests"),
    ("apps/*/services/**/*.py", r"\.(views|urls)(\.|$)|^apps\.accounts\.auth", "services don't see requests"),
    ("apps/*/serializers.py", r"\.(views|urls)(\.|$)", "serializers don't import views"),
    ("**/*.py", r"^dev_tools(\.|$)", "production code never depends on development tools"),
]

# The apps, bottom to top (AGENTS.md, "App dependency order"). An app's services, serializers and helpers may import
# only apps further up this list; views, urls and management commands are the composition layer and may use any app.
# linkedin_client is the LinkedIn gateway: it imports no app at all.
APP_ORDER = [
    "linkedin_client",
    "workspace",
    "accounts",
    "pages",
    "brand",
    "analytics",
    "content",
    "ingestion",
    "linkedin_connect",
    "publishing",
    "recommendations",
    "leads",
    "news",
    "ai",
    "ops",
]
ENTRY_POINTS = ("views.py", "urls.py")
ENTRY_POINT_DIRS = ("views/", "management/")

# Removed for good (see docs/ARCHITECTURE.md, "Decisions"). Bringing one back is a product decision, not a refactor.
REMOVED = {
    r"\bLinkedInConnection\b|\bOAuthState\b|member_client|w_member_social": "publishing to personal LinkedIn profiles",
    r"\bLoginAttempt\b": "the plain-email sign-in log (use ratelimit.SIGNIN_FAILED_EMAIL)",
    r"\bimport_legacy\b|LEGACY_DATABASE_URL": "the one-off import from the old FastAPI database",
}


# The app works for any company and market (Settings -> Market). A country, time zone or currency written into the code
# would quietly assume one market again; it belongs in the presets (common/constants/markets.py) or the company's profile.
MARKET_WORDS = r"\b(UAE|Asia/Dubai|AED)\b"
MARKET_WORDS_ALLOWED = {
    "common/constants/markets.py": "the presets: the one place for country, zone and currency values",
    "apps/workspace/services/calendar_data.py": "the dates of each country's calendar (holiday names like UAE National Day)",
}


# Called by Django or DRF by name, never from our code (for the dead-code check)
FRAMEWORK_CLASSES = {"Meta", "Command", "IsSignedIn"}
FRAMEWORK_CLASS_ENDINGS = ("Admin", "Config", "Middleware", "Backend", "Validator", "Filter", "Authentication")
FRAMEWORK_METHODS = {
    "handle",
    "add_arguments",
    "authenticate",
    "authenticate_header",
    "has_permission",
    "has_add_permission",
    "has_change_permission",
    "has_perm",
    "has_perms",
    "has_module_perms",
    "create_superuser",
    "validate",
    "get_help_text",
    "send_messages",
    # DRF serializers and fields
    "to_internal_value",
    "to_representation",
    "run_validation",
    "enforce_timezone",
    "ready",
}
# DRF calls these by name: validate_<field> on serializers, get_<field> for SerializerMethodField
FRAMEWORK_METHOD_PREFIXES = ("validate_", "get_")


def _files(package: str):
    path = ROOT / package
    files = [path] if path.suffix == ".py" else path.rglob("*.py")
    for f in files:
        rel = f.relative_to(ROOT).as_posix()
        if "/migrations/" not in rel and "__pycache__" not in rel:
            yield f, rel


def _production_files():
    for package in PRODUCTION:
        yield from _files(package)


def imports(path: Path) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.append((node.lineno, node.module))
        elif isinstance(node, ast.Import):
            out += [(node.lineno, a.name) for a in node.names]
    return out


class StructureTests(SimpleTestCase):
    def test_imports_point_down_the_layers(self):
        problems = []
        for pattern, banned, why in FORBIDDEN:
            files = _production_files() if pattern == "**/*.py" else ((f, f.relative_to(ROOT).as_posix()) for f in ROOT.glob(pattern))
            for f, rel in files:
                if "/migrations/" in rel:
                    continue
                problems += [f"{rel}:{line} imports {mod} ({why})" for line, mod in imports(f) if re.search(banned, mod)]
        self.assertEqual(problems, [], "Imports against the layer rule (docs/ARCHITECTURE.md):\n" + "\n".join(problems))

    def test_apps_depend_downwards(self):
        position = {app: i for i, app in enumerate(APP_ORDER)}
        apps_dir = ROOT / "apps"
        unlisted = sorted(d.name for d in apps_dir.iterdir() if (d / "__init__.py").exists() and d.name not in position)
        self.assertEqual(unlisted, [], "Add each app to APP_ORDER (and to AGENTS.md):\n" + "\n".join(unlisted))
        problems = []
        for app in APP_ORDER:
            for f in (apps_dir / app).rglob("*.py"):
                inside = f.relative_to(apps_dir / app).as_posix()
                if "__pycache__" in inside or inside in ENTRY_POINTS or inside.startswith(ENTRY_POINT_DIRS):
                    continue
                for line, mod in imports(f):
                    parts = mod.split(".")
                    if parts[0] != "apps" or len(parts) < 2 or parts[1] == app:
                        continue
                    other = parts[1]
                    if app == "linkedin_client" or position.get(other, len(APP_ORDER)) >= position[app]:
                        problems.append(f"apps/{app}/{inside}:{line} imports {mod} ({other} is not below {app})")
        self.assertEqual(problems, [], "An app imports one that is not below it (AGENTS.md, App dependency order):\n" + "\n".join(problems))

    def test_settings_are_read_in_one_place(self):
        """The app reads the environment only in common/conf.py (Django wiring: config/)."""
        problems = [
            rel
            for f, rel in _production_files()
            if rel != "common/conf.py" and not rel.startswith("config/") and re.search(r"\bos\.(environ|getenv)\b", f.read_text(encoding="utf-8-sig"))
        ]
        self.assertEqual(problems, [], "Read the setting in common/conf.py instead:\n" + "\n".join(problems))

    def test_no_dead_code(self):
        """No function, class or method that nothing uses (vulture; tests and dev_tools count as users). Django and
        Pydantic call some by name, so those are allowed by name below. Delete dead code; don't add it here."""
        try:
            import vulture
        except ImportError:
            self.skipTest("vulture is installed from requirements-dev.txt")
        v = vulture.Vulture()
        v.scavenge([str(ROOT / p) for p in (*PRODUCTION, "dev_tools", "tests")], exclude=["*/migrations/*"])
        dead = []
        for item in v.get_unused_code(min_confidence=60):
            rel = Path(item.filename).resolve().relative_to(ROOT).as_posix()
            if "/tests/" in rel or item.typ not in ("function", "class", "method"):
                continue
            if item.typ == "class" and (item.name in FRAMEWORK_CLASSES or item.name.endswith(FRAMEWORK_CLASS_ENDINGS)):
                continue
            if item.typ == "method" and (
                item.name in FRAMEWORK_METHODS or item.name.startswith(("_", *FRAMEWORK_METHOD_PREFIXES))
            ):  # _x: Pydantic validators
                continue
            dead.append(f"{rel}:{item.first_lineno} {item.typ} {item.name}")
        self.assertEqual(dead, [], "Unused code (delete it):\n" + "\n".join(dead))

    def test_removed_features_stay_removed(self):
        problems = []
        for package in (*PRODUCTION, "dev_tools"):
            for f, rel in _files(package):
                text = f.read_text(encoding="utf-8-sig")
                problems += [f"{rel}: {why}" for pattern, why in REMOVED.items() if re.search(pattern, text)]
        self.assertEqual(problems, [], "Code for a removed feature (see docs/ARCHITECTURE.md, Decisions):\n" + "\n".join(problems))

    def test_no_fixed_market_in_the_code(self):
        problems = []
        for package in PRODUCTION:
            for f, rel in _files(package):
                if rel in MARKET_WORDS_ALLOWED:
                    continue
                for n, line in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
                    if re.search(MARKET_WORDS, line):
                        problems.append(f"{rel}:{n}: {line.strip()[:100]}")
        self.assertEqual(
            problems, [], "A fixed market in the code; use the market profile (apps/workspace/services/market.py):\n" + "\n".join(problems)
        )
