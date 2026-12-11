"""Password sign-in, tokens and sessions, signed-in devices, limits per network, the /admin login, health."""

from datetime import timedelta
from unittest import mock

import jwt
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.auth.cookies import ACCESS_COOKIE, REFRESH_COOKIE
from common.conf import jwt_signing_key
from common.timeutil import now_utc
from core.models import AuthSession, RefreshToken, User
from tests.auth_base import PASSWORD, AuthTestCase


class PasswordAndTokenTests(AuthTestCase):
    def test_sign_in_sets_two_httponly_cookies(self):
        c, r = self.login("ADMIN@avaibe.com ", PASSWORD)
        self.assertEqual(r.status_code, 200)
        access, refresh = r.cookies[ACCESS_COOKIE], r.cookies[REFRESH_COOKIE]
        self.assertTrue(access["httponly"] and refresh["httponly"])
        self.assertEqual(refresh["path"], "/api/v1/auth/")  # the refresh token only goes to the sign-in endpoints
        self.assertEqual(c.get("/api/v1/auth/me").json()["user"]["company"], {"id": self.company.id, "name": "AVAIBE"})
        self.assertEqual(c.get("/api/v1/accounts").status_code, 200)

    def test_wrong_password_and_unknown_email_look_the_same_then_lock(self):
        _, wrong = self.login("admin@avaibe.com", "nope")
        _, unknown = self.login("nobody@avaibe.com", "nope")
        self.assertEqual((wrong.status_code, unknown.status_code), (401, 401))
        self.assertEqual(wrong.json(), unknown.json())
        for _ in range(4):
            self.login("admin@avaibe.com", "nope")
        _, locked = self.login("admin@avaibe.com", PASSWORD)  # right password, but locked for now
        self.assertEqual(locked.status_code, 429)

    @override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.Argon2PasswordHasher"])
    def test_passwords_are_stored_as_argon2id_hashes(self):
        u = User.objects.create_user("hash@avaibe.com", PASSWORD, company=self.company)
        self.assertTrue(u.password.startswith("argon2$argon2id$"))
        self.assertNotIn(PASSWORD, u.password)
        self.assertTrue(u.check_password(PASSWORD))

    def test_refresh_rotates_and_a_reused_token_signs_the_session_out(self):
        c, r = self.login("admin@avaibe.com", PASSWORD)
        first = r.cookies[REFRESH_COOKIE].value
        r2 = c.post("/api/v1/auth/refresh")
        self.assertEqual(r2.status_code, 200)
        self.assertNotEqual(r2.cookies[REFRESH_COOKIE].value, first)
        self.assertEqual(RefreshToken.objects.filter(used_at__isnull=True).count(), 1)
        self.assertFalse(RefreshToken.objects.filter(token_hash=first).exists())  # stored as a hash, never as is

        thief = APIClient()
        thief.cookies[REFRESH_COOKIE] = first
        with mock.patch("apps.accounts.services.tokens.REUSE_GRACE", timedelta(0)):
            self.assertEqual(thief.post("/api/v1/auth/refresh").status_code, 401)
        self.assertEqual(AuthSession.objects.get().revoked_reason, "token_reuse")
        self.assertEqual(c.get("/api/v1/accounts").status_code, 401)  # the real browser is signed out too

    def test_two_tabs_refreshing_at_once_are_not_treated_as_theft(self):
        c, r = self.login("admin@avaibe.com", PASSWORD)
        first = r.cookies[REFRESH_COOKIE].value
        c.post("/api/v1/auth/refresh")
        other_tab = APIClient()
        other_tab.cookies[REFRESH_COOKIE] = first
        self.assertEqual(other_tab.post("/api/v1/auth/refresh").status_code, 200)
        self.assertIsNone(AuthSession.objects.get().revoked_at)

    def test_sign_out_ends_the_session_at_once(self):
        c, _ = self.login("admin@avaibe.com", PASSWORD)
        token = c.cookies[ACCESS_COOKIE].value
        self.assertEqual(c.post("/api/v1/auth/logout").status_code, 200)
        replay = APIClient()
        replay.cookies[ACCESS_COOKIE] = token  # a copy of the (still unexpired) access token
        self.assertEqual(replay.get("/api/v1/accounts").status_code, 401)

    def test_turning_someone_off_ends_their_access_at_once(self):
        v = self.as_user(self.admin2)
        self.assertEqual(v.get("/api/v1/accounts").status_code, 200)
        User.objects.filter(id=self.admin2.id).update(is_active=False)  # staff, in the database screens
        self.assertEqual(v.get("/api/v1/accounts").status_code, 401)

    def test_forged_or_expired_access_tokens_are_refused(self):
        s = AuthSession.objects.create(user=self.admin, method="password", expires_at=now_utc() + timedelta(days=1))
        claims = {"sub": str(self.admin.id), "sid": str(s.id), "typ": "access", "iss": "avaibe", "iat": now_utc()}
        for token in (
            jwt.encode({**claims, "exp": now_utc() + timedelta(minutes=5)}, "someone-elses-key", algorithm="HS256"),
            jwt.encode({**claims, "exp": now_utc() - timedelta(minutes=1)}, jwt_signing_key(), algorithm="HS256"),
            "not-a-token",
        ):
            c = APIClient()
            c.cookies[ACCESS_COOKIE] = token
            self.assertEqual(c.get("/api/v1/accounts").status_code, 401)

    def test_writes_need_the_csrf_header(self):
        c = APIClient(enforce_csrf_checks=True)
        self.assertEqual(c.post("/api/v1/auth/login", {"email": "admin@avaibe.com", "password": PASSWORD}, format="json").status_code, 403)
        c.get("/api/v1/auth/me")  # hands out the csrftoken cookie
        csrf = c.cookies["csrftoken"].value
        r = c.post("/api/v1/auth/login", {"email": "admin@avaibe.com", "password": PASSWORD}, format="json", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(r.status_code, 200)

    def test_change_password_signs_out_other_devices(self):
        laptop, _ = self.login("admin@avaibe.com", PASSWORD)
        phone, _ = self.login("admin@avaibe.com", PASSWORD)
        r = laptop.post("/api/v1/auth/password", {"current": PASSWORD, "new": "short"}, format="json")
        self.assertEqual(r.status_code, 400)  # too short / too weak
        r = laptop.post("/api/v1/auth/password", {"current": PASSWORD, "new": "river-copper-77-orbit"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(laptop.get("/api/v1/accounts").status_code, 200)
        self.assertEqual(phone.get("/api/v1/accounts").status_code, 401)


class SessionListTests(AuthTestCase):
    """Your signed-in devices: listed, and you can sign one (or all others) out. Never someone else's."""

    WINDOWS_CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    IPHONE_SAFARI = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    )

    def test_device_names(self):
        from apps.accounts.services.sessions import describe_device

        self.assertEqual(describe_device(self.WINDOWS_CHROME), "Chrome on Windows")
        self.assertEqual(describe_device(self.IPHONE_SAFARI), "Safari on iPhone")
        self.assertEqual(describe_device(self.WINDOWS_CHROME.replace("Safari/537.36", "Safari/537.36 Edg/130.0")), "Edge on Windows")
        self.assertEqual(describe_device(""), "Unknown device")

    def test_list_marks_this_device_and_signs_out_another(self):
        from apps.accounts.services import tokens

        phone = tokens.start_session(User.objects.get(id=self.admin.id), "password", self.IPHONE_SAFARI)
        c = self.as_user(self.admin)
        rows = c.get("/api/v1/auth/sessions").json()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(r["current"] for r in rows), 1)
        self.assertIn("Safari on iPhone", [r["device"] for r in rows])
        current = next(r["id"] for r in rows if r["current"])
        self.assertEqual(c.delete(f"/api/v1/auth/sessions/{current}").status_code, 400)  # use Sign out for this one
        self.assertEqual(c.delete(f"/api/v1/auth/sessions/{phone.session.id}").status_code, 204)
        self.assertIsNotNone(AuthSession.objects.get(id=phone.session.id).revoked_at)
        self.assertEqual(len(c.get("/api/v1/auth/sessions").json()), 1)

    def test_cannot_touch_another_persons_session(self):
        from apps.accounts.services import tokens

        theirs = tokens.start_session(User.objects.get(id=self.admin2.id), "password", "")
        c = self.as_user(self.admin)
        self.assertEqual(c.delete(f"/api/v1/auth/sessions/{theirs.session.id}").status_code, 404)
        self.assertEqual(c.delete("/api/v1/auth/sessions/not-a-uuid").status_code, 404)
        self.assertIsNone(AuthSession.objects.get(id=theirs.session.id).revoked_at)

    def test_sign_out_all_other_devices(self):
        from apps.accounts.services import tokens

        user = User.objects.get(id=self.admin.id)
        for _ in range(2):
            tokens.start_session(user, "password", "")
        c = self.as_user(self.admin)
        self.assertEqual(c.post("/api/v1/auth/sessions/sign-out-others").json()["signed_out"], 2)
        rows = c.get("/api/v1/auth/sessions").json()
        self.assertEqual([r["current"] for r in rows], [True])


class IpLimitTests(AuthTestCase):
    """Limits per network catch one source trying many accounts, which the per-email lockout can't see."""

    def fail_from(self, ip, n, start=0):
        for i in range(start, start + n):
            c = APIClient(REMOTE_ADDR=ip)
            c.post("/api/v1/auth/login", {"email": f"person{i}@avaibe.com", "password": "Welcome2026!"}, format="json")

    def test_many_accounts_from_one_network_are_blocked(self):
        with mock.patch.dict(
            "apps.accounts.services.ratelimit.LIMITS", {"signin_failed": (3, timedelta(minutes=15)), "reset_requested": (10, timedelta(hours=1))}
        ):
            self.fail_from("203.0.113.7", 3)
            blocked = APIClient(REMOTE_ADDR="203.0.113.7").post(
                "/api/v1/auth/login", {"email": "admin@avaibe.com", "password": PASSWORD}, format="json"
            )
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("this network", blocked.json()["detail"])
            # Another network is unaffected, and the account itself was never locked
            ok = APIClient(REMOTE_ADDR="198.51.100.9").post("/api/v1/auth/login", {"email": "admin@avaibe.com", "password": PASSWORD}, format="json")
            self.assertEqual(ok.status_code, 200)

    def test_the_address_is_not_stored(self):
        from core.models import RateEvent

        self.fail_from("203.0.113.7", 1)
        row = RateEvent.objects.get(kind="signin_failed")
        self.assertNotIn("203.0.113.7", row.key_hash)
        self.assertEqual(len(row.key_hash), 64)
        self.assertNotIn("@", RateEvent.objects.get(kind="signin_failed_email").key_hash)  # the email is hashed too

    @override_settings(
        EMAIL_HOST="smtp.test.invalid", DEFAULT_FROM_EMAIL="x@test.invalid", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
    )
    def test_reset_requests_limited_per_network(self):
        with (
            mock.patch("apps.accounts.services.resets._in_background", side_effect=lambda fn: fn()),
            mock.patch(
                "apps.accounts.services.ratelimit.LIMITS", {"signin_failed": (20, timedelta(minutes=15)), "reset_requested": (2, timedelta(hours=1))}
            ),
        ):
            c = APIClient(REMOTE_ADDR="203.0.113.7")
            codes = [c.post("/api/v1/auth/password-reset/request", {"email": f"p{i}@avaibe.com"}, format="json").status_code for i in range(3)]
            self.assertEqual(codes, [200, 200, 429])

    def test_client_ip_behind_a_proxy(self):
        from django.test import RequestFactory

        from apps.accounts.auth import client_ip as mod

        req = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.7")
        with mock.patch.object(mod, "TRUSTED_PROXY_COUNT", 0):
            self.assertEqual(mod.client_ip(req), "10.0.0.1")  # no proxy configured: the direct address
        with mock.patch.object(mod, "TRUSTED_PROXY_COUNT", 1):
            self.assertEqual(mod.client_ip(req), "203.0.113.7")  # the entry the proxy added, not the visitor's own claim
        bare = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1")
        with mock.patch.object(mod, "TRUSTED_PROXY_COUNT", 1):
            self.assertEqual(mod.client_ip(bare), "10.0.0.1")  # header missing: fall back rather than fail


class AdminLoginTests(AuthTestCase):
    """The database screens' login has the app's protections."""

    def test_admin_login_has_the_same_lockout_and_is_staff_only(self):
        User.objects.filter(id=self.owner.id).update(is_staff=True)
        c = APIClient()
        self.assertEqual(c.post("/admin/login/", {"username": "admin@avaibe.com", "password": PASSWORD}).status_code, 200)  # not staff: form again
        for _ in range(5):
            c.post("/admin/login/", {"username": "owner@avaibe.com", "password": "wrong-pass-1"})
        r = c.post("/admin/login/", {"username": "owner@avaibe.com", "password": PASSWORD})
        self.assertEqual(r.status_code, 200)  # locked: the right password is refused for now
        self.assertEqual(self.login("owner@avaibe.com", PASSWORD)[1].status_code, 429)  # the same lock as the app
        from core.models import RateEvent

        self.assertNotIn("owner@avaibe.com", str(list(RateEvent.objects.values_list("key_hash", flat=True))))  # hashed
        RateEvent.objects.all().delete()
        r = c.post("/admin/login/", {"username": "owner@avaibe.com", "password": PASSWORD})
        self.assertEqual(r.status_code, 302)  # staff, right password: in


class HealthTests(AuthTestCase):
    def test_whoami_shows_the_callers_own_address_as_the_app_sees_it(self):
        from apps.accounts.auth import client_ip as mod

        c = APIClient(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.7, 76.76.21.21")
        self.assertNotIn("your_ip", c.get("/api/health").json())
        with mock.patch.object(mod, "TRUSTED_PROXY_COUNT", 2):
            self.assertEqual(c.get("/api/health?whoami=1").json()["your_ip"], "203.0.113.7")
