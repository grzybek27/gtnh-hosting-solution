"""Testy panelu gtnh-web (tylko stdlib: python -m unittest discover -s tests/python -v).

Moduł src/gtnh-web nie ma rozszerzenia .py, więc ładujemy go przez SourceFileLoader.
Wszystkie ścieżki (gtnh.conf, konta, GTNH_HOME) wskazują na katalog tymczasowy,
ustawiany w zmiennych środowiskowych PRZED importem.
"""
import hashlib
import http.client
import gzip
import io
import json
import os
import re
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = tempfile.mkdtemp(prefix="gtnh-web-test-")
HOME = os.path.join(TMP, "gtnh")
for d in ("server/config", "overlay/config", "state", "releases", "backups", "bin"):
    os.makedirs(os.path.join(HOME, d), exist_ok=True)
with open(os.path.join(TMP, "gtnh.conf"), "w", encoding="utf-8") as f:
    f.write(f'GTNH_HOME="{HOME}"\nWEB_PORT=0\nWEB_BIND=127.0.0.1\n')
os.environ.update(
    GTNH_CONF=os.path.join(TMP, "gtnh.conf"),
    GTNH_WEB_USERS=os.path.join(TMP, "web", "users.json"),
    GTNH_WEB_PASSWD=os.path.join(TMP, "web.passwd"),
    GTNH_WEB_CREDS=os.path.join(TMP, "gtnh-web.creds"),
    GTNH_WEB_SESSIONS=os.path.join(TMP, "web", "sessions.json"),
    GTNH_WEB_JOB=os.path.join(TMP, "web", "job.json"),
    GTNH_BIN="/opt/gtnh/bin/gtnh",
    GTNH_PRIV="/opt/gtnh/bin/gtnh-priv",
    GTNH_WEB_HTML=os.path.join(REPO, "src", "gtnh-web.html"),
)

_loader = SourceFileLoader("gtnh_web", os.path.join(REPO, "src", "gtnh-web"))
web = module_from_spec(spec_from_loader("gtnh_web", _loader))
_loader.exec_module(web)

# PBKDF2 z 600k iteracji jest celowo wolny; w testach (poza jednym) liczymy szybciej.
_real_hash = web.hash_pw
web.hash_pw = lambda pw, iters=1000: _real_hash(pw, iters)
web.print = lambda *a, **k: None  # linie audytu (journal) nie zaśmiecają wyniku testów


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def reset_auth():
    web.SESSIONS.clear()
    web.FAILS.clear()
    web.AUDIT.clear()
    try:
        os.remove(web.USERS_FILE)
    except OSError:
        pass
    web._USERS_CACHE.update(mtime=None, data={})


def make_users(**roles):
    users = {}
    for login, role in roles.items():
        web.user_add(users, login, role, f"{login}-password-123")
    web.save_users(users)
    return users


# ------------------------------------------------------------------ hasła ---
class PasswordTests(unittest.TestCase):
    def test_real_hash_format_and_iterations(self):
        h = _real_hash("correct horse battery")
        algo, iters, salt, dk = h.split("$")
        self.assertEqual(algo, "pbkdf2_sha256")
        self.assertGreaterEqual(int(iters), 600000)
        import base64
        self.assertEqual(len(base64.b64decode(salt)), 16)
        self.assertTrue(web.verify_pw("correct horse battery", h))
        self.assertFalse(web.verify_pw("correct horse batterY", h))

    def test_salt_is_random(self):
        self.assertNotEqual(web.hash_pw("same-password"), web.hash_pw("same-password"))

    def test_malformed_hash_is_rejected(self):
        for bad in ("", "plaintext", "md5$1$x$y", "pbkdf2_sha256$x$y$z", "pbkdf2_sha256$1000$!!$!!"):
            self.assertFalse(web.verify_pw("x", bad), bad)

    def test_password_rules(self):
        web.check_password_rules("a" * 10)
        for bad in ("short", "a" * 9, "a" * 257, "line\nbreak-long-enough"):
            with self.assertRaises(web.ApiError):
                web.check_password_rules(bad)

    def test_login_names(self):
        for ok in ("admin", "ola", "kuba_2", "a.b-c", "x" + "y" * 31):
            self.assertRegex(ok, web.LOGIN_RE)
        for bad in ("A", "1abc", "a", "Admin", "with space", "x" * 33, "ąę", "a/b", "../x", ""):
            self.assertIsNone(web.LOGIN_RE.match(bad), bad)

    def test_no_plaintext_on_disk(self):
        reset_auth()
        make_users(admin="admin")
        raw = read_text(web.USERS_FILE)
        self.assertNotIn("admin-password-123", raw)
        if os.name == "posix":
            self.assertEqual(os.stat(web.USERS_FILE).st_mode & 0o777, 0o600)


# ------------------------------------------------------------------ konta ---
class UserManagementTests(unittest.TestCase):
    def setUp(self):
        reset_auth()

    def test_add_validation(self):
        users = {}
        web.user_add(users, "ola", "viewer", "ola-password-1")
        with self.assertRaises(web.ApiError):
            web.user_add(users, "ola", "viewer", "ola-password-1")  # duplikat
        with self.assertRaises(web.ApiError):
            web.user_add(users, "Bad Name", "viewer", "ola-password-1")
        with self.assertRaises(web.ApiError):
            web.user_add(users, "kuba", "root", "ola-password-1")
        with self.assertRaises(web.ApiError):
            web.user_add(users, "kuba", "viewer", "short")

    def test_last_admin_is_protected(self):
        users = make_users(admin="admin", ola="viewer")
        with self.assertRaises(web.ApiError):
            web.user_update(users, "admin", role="operator")
        with self.assertRaises(web.ApiError):
            web.user_update(users, "admin", disabled=True)
        with self.assertRaises(web.ApiError):
            web.user_delete(users, "admin")
        # z drugim adminem już można
        web.user_update(users, "ola", role="admin")
        web.user_update(users, "admin", role="viewer")
        self.assertEqual(users["admin"]["role"], "viewer")

    def test_disabled_admin_does_not_count(self):
        users = make_users(admin="admin", bob="admin")
        web.user_update(users, "bob", disabled=True)
        with self.assertRaises(web.ApiError):
            web.user_delete(users, "admin")


# ----------------------------------------------------------------- sesje ---
class SessionTests(unittest.TestCase):
    def setUp(self):
        reset_auth()
        self.users = make_users(admin="admin", ola="viewer")

    def login(self, who):
        return web.new_session(who, web.load_users()[who]["pw_changed"])

    def test_valid_session(self):
        tok = self.login("ola")
        self.assertEqual(web.session_user(tok), ("ola", "viewer"))
        self.assertIsNone(web.session_user("nope"))
        self.assertIsNone(web.session_user(None))

    def test_expired_session(self):
        tok = self.login("ola")
        web.SESSIONS[web.skey(tok)]["exp"] = time.time() - 1
        self.assertIsNone(web.session_user(tok))

    def _change(self, **kw):
        users = web.load_users()
        web.user_update(users, "ola", **kw)
        web.save_users(users)

    def test_password_change_invalidates(self):
        tok = self.login("ola")
        self._change(pw="new-password-456")
        self.assertIsNone(web.session_user(tok))

    def test_disable_invalidates(self):
        tok = self.login("ola")
        self._change(disabled=True)
        self.assertIsNone(web.session_user(tok))

    def test_role_change_invalidates(self):
        tok = self.login("ola")
        self._change(role="operator")
        self.assertIsNone(web.session_user(tok))

    def test_delete_invalidates(self):
        tok = self.login("ola")
        users = web.load_users()
        web.user_delete(users, "ola")
        web.save_users(users)
        self.assertIsNone(web.session_user(tok))

    def test_change_from_cli_is_seen(self):
        """Zmiana pliku poza procesem (gtnh web user …) bez wywołania drop_sessions."""
        tok = self.login("ola")
        data = json.loads(read_text(web.USERS_FILE))
        data["users"]["ola"]["disabled"] = True
        with open(web.USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
        st = os.stat(web.USERS_FILE)
        os.utime(web.USERS_FILE, (st.st_atime, st.st_mtime + 5))
        self.assertIsNone(web.session_user(tok))


# ------------------------------------------------------------- rate limit ---
class RateLimitTests(unittest.TestCase):
    def setUp(self):
        reset_auth()

    def test_blocks_after_limit(self):
        for _ in range(4):
            web.note_fail("user:ola", 5)
            self.assertEqual(web.throttled("user:ola"), 0)
        web.note_fail("user:ola", 5)
        self.assertGreater(web.throttled("user:ola"), 0)

    def test_backoff_grows_and_is_capped(self):
        waits = []
        for _ in range(12):
            web.note_fail("ip:1.2.3.4", 5)
            waits.append(web.throttled("ip:1.2.3.4"))
        blocked = [w for w in waits if w > 0]
        self.assertTrue(all(b >= a - 1 for a, b in zip(blocked, blocked[1:])))
        self.assertLessEqual(max(waits), 900 + 1)

    def test_keys_are_independent(self):
        for _ in range(6):
            web.note_fail("user:ola", 5)
        self.assertEqual(web.throttled("user:kuba"), 0)


# ---------------------------------------------------------- macierz ról ---
# Każdy endpoint MUSI tu być. Nowy route bez wpisu = czerwony test.
EXPECTED_ROLE = {
    "api_get_me": "viewer", "api_post_logout": "viewer", "api_post_account_password": "viewer",
    "api_get_status": "viewer", "api_get_metrics": "viewer", "api_get_logs": "viewer", "api_get_logfile": "viewer",
    "api_get_job": "viewer", "api_get_players": "viewer", "api_get_players_stats": "viewer", "api_get_setup_info": "admin", "api_get_setup_versions": "admin", "api_post_setup_draft": "admin",
    "api_post_setup_install": "admin", "api_post_setup_upload": "admin", "api_put_setup_upload": "admin", "api_get_schedule": "viewer",
    "api_get_mods": "viewer", "api_get_subackups": "viewer",
    "api_post_cmd": "operator", "api_post_players": "operator", "api_post_action": "operator",
    "api_get_users": "admin", "api_post_users": "admin", "api_get_audit": "admin",
    "api_get_props": "admin", "api_post_props": "admin", "api_post_rcon_setup": "admin",
    "api_get_gtnhconf": "admin", "api_post_gtnhconf": "admin", "api_post_jvm_custom": "admin",
    "api_post_proxy_trust": "admin",
    "api_post_schedule": "admin",
    "api_get_backups_download": "admin", "api_post_backups_delete": "admin",
    "api_post_mods": "admin", "api_put_mods_upload": "admin",
    "api_get_files": "admin", "api_get_files_read": "admin", "api_get_files_download": "admin",
    "api_post_files_write": "admin", "api_post_files_mkdir": "admin", "api_post_files_rename": "admin",
    "api_post_files_delete": "admin", "api_put_files_upload": "admin",
    "api_get_configs": "admin", "api_get_configs_search": "admin", "api_post_configs": "admin",
    "api_post_subackups_config": "admin", "api_get_subackups_download": "admin", "api_post_subackups_delete": "admin",
    "api_get_prism": "viewer", "api_get_prism_download": "viewer",
    "api_get_profile": "admin", "api_post_profile_cancel": "operator", "api_get_updates": "admin",
    "api_post_prism": "admin", "api_put_prism_upload": "admin",
}


def required_role(name):
    method = name.split("_")[1]
    return web.PERMS.get(name, "viewer" if method == "get" else "admin")


class RoleMatrixTests(unittest.TestCase):
    def test_every_route_has_expected_role(self):
        routes = {n for n in dir(web.Handler) if n.startswith("api_")}
        self.assertEqual(routes - set(EXPECTED_ROLE), set(), "nowy endpoint bez wpisu w EXPECTED_ROLE")
        self.assertEqual(set(EXPECTED_ROLE) - routes, set(), "EXPECTED_ROLE ma nieistniejący endpoint")
        for name in sorted(routes):
            self.assertEqual(required_role(name), EXPECTED_ROLE[name], name)

    def test_perms_only_reference_existing_routes(self):
        for name in web.PERMS:
            self.assertTrue(hasattr(web.Handler, name), name)
            self.assertIn(web.PERMS[name], web.ROLES)

    def test_operator_actions(self):
        self.assertTrue(web.OPERATOR_ACTIONS <= set(web.ACTIONS))
        for dangerous in ("update", "rebuild", "restore", "su-restore", "cleanup", "self-update", "java-update", "gtnh-backup"):
            self.assertNotIn(dangerous, web.OPERATOR_ACTIONS)


# ------------------------------------------------------- reverse proxy IP ---
class FakeHandler(web.Handler):
    def __init__(self, peer, headers):  # bez gniazda
        self.client_address = (peer, 12345)
        self.headers = headers


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(web.CONF)

    def tearDown(self):
        web.CONF.clear()
        web.CONF.update(self.saved)

    def ip(self, peer, xff=None, proto=None):
        h = {}
        if xff is not None:
            h["X-Forwarded-For"] = xff
        if proto is not None:
            h["X-Forwarded-Proto"] = proto
        return FakeHandler(peer, h)

    def test_untrusted_by_default(self):
        web.CONF.update(WEB_TRUST_PROXY="no", WEB_PROXY_FROM="10.0.0.2")
        self.assertEqual(self.ip("10.0.0.2", "6.6.6.6").ip(), "10.0.0.2")

    def test_trusted_proxy(self):
        web.CONF.update(WEB_TRUST_PROXY="yes", WEB_PROXY_FROM="10.0.0.2")
        self.assertEqual(self.ip("10.0.0.2", "203.0.113.7").ip(), "203.0.113.7")
        # klient podrabia XFF: liczy się ostatni adres przed naszym proxy
        self.assertEqual(self.ip("10.0.0.2", "1.1.1.1, 203.0.113.7").ip(), "203.0.113.7")

    def test_spoof_from_outside_proxy_is_ignored(self):
        web.CONF.update(WEB_TRUST_PROXY="yes", WEB_PROXY_FROM="10.0.0.2")
        self.assertEqual(self.ip("192.168.1.50", "1.1.1.1").ip(), "192.168.1.50")

    def test_empty_proxy_list_trusts_nobody(self):
        web.CONF.update(WEB_TRUST_PROXY="yes", WEB_PROXY_FROM="")
        self.assertEqual(self.ip("10.0.0.2", "1.1.1.1").ip(), "10.0.0.2")

    def test_secure_cookie_only_behind_trusted_https_proxy(self):
        web.CONF.update(WEB_TRUST_PROXY="yes", WEB_PROXY_FROM="10.0.0.2")
        self.assertIn("Secure", self.ip("10.0.0.2", "1.1.1.1", "https")._cookie("t", 10))
        self.assertNotIn("Secure", self.ip("10.0.0.2", "1.1.1.1", "http")._cookie("t", 10))
        self.assertNotIn("Secure", self.ip("192.168.1.50", None, "https")._cookie("t", 10))
        c = self.ip("10.0.0.2")._cookie("t", 10)
        self.assertIn("HttpOnly", c)
        self.assertIn("SameSite=Strict", c)


# ------------------------------------------------------- regexy = gtnh-priv ---
class RegexTests(unittest.TestCase):
    def test_jar_name(self):
        for ok in ("journeymap-1.7.10-5.2.33-unlimited.jar", "Mod (fix)+1.jar", "a.jar", "X_y.z-1.jar"):
            self.assertRegex(ok, web.JAR_NAME)
        for bad in ("../x.jar", "x.zip", ".hidden.jar", "-x.jar", "mod[1].jar", "zażółć.jar", "a/b.jar",
                    "a\nb.jar", "x" * 129 + ".jar", "ｍod.jar"):
            self.assertIsNone(web.JAR_NAME.match(bad), bad)

    def test_version(self):
        for ok in ("2.9.2", "2.8.0-beta-2", "2.9.0-RC1", "1.2.3.4"):
            self.assertRegex(ok, web.VERSION_RE)
        for bad in ("2", "latest", "2.9.2;rm", "../2.9", "2.9.2 ", "2.9.2-", "v2.9.2"):
            self.assertIsNone(web.VERSION_RE.match(bad), bad)

    def test_backup_name(self):
        self.assertRegex("gtnh-20261220-120000-2.9.2-manual.tar.zst", web.BACKUP_NAME)
        for bad in ("../gtnh-x.tar.zst", "gtnh-x.tar.gz", "x/gtnh-a.tar.zst"):
            self.assertIsNone(web.BACKUP_NAME.match(bad), bad)


# -------------------------------------------------------- server.properties ---
class PropsTests(unittest.TestCase):
    def setUp(self):
        with open(web.props_path(), "w", encoding="utf-8") as f:
            f.write("#Minecraft server properties\nmotd=GT\\:New Horizons\nwhite-list=true\n")

    def test_roundtrip_escapes(self):
        self.assertEqual(dict(web.props_list())["motd"], "GT:New Horizons")
        web.props_save({"motd": "Zażółć: a=b #1"})
        self.assertEqual(dict(web.props_list())["motd"], "Zażółć: a=b #1")

    def test_newline_cannot_inject_a_key(self):
        web.props_save({"motd": "hi\nenable-rcon=true\r\nop-permission-level=4"})
        props = dict(web.props_list())
        self.assertNotIn("enable-rcon", props)
        self.assertNotIn("op-permission-level", props)
        self.assertEqual(props["motd"], "hi\nenable-rcon=true\r\nop-permission-level=4")
        self.assertEqual(len(read_text(web.props_path()).splitlines()), 3)


# ------------------------------------------------------------ ścieżki plików ---
class PathTests(unittest.TestCase):
    def test_only_server_and_overlay(self):
        self.assertEqual(web.safe_path("server/config"), os.path.realpath(os.path.join(HOME, "server", "config")))
        self.assertEqual(web.safe_path(""), web.ROOT)
        for bad in ("state", "releases/2.9.2", "backups", "../", "server/../state", "/etc/passwd",
                    "server/../../", "serverx", "overlayx/a"):
            with self.assertRaises(PermissionError, msg=bad):
                web.safe_path(bad)

    def test_root_listing_shows_only_tops(self):
        names = {e["name"] for e in web.list_dir("")["entries"]}
        self.assertEqual(names, set(web.FILE_TOPS))

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "symlinki")
    def test_symlink_escape(self):
        link = os.path.join(HOME, "server", "evil")
        if not os.path.islink(link):
            os.symlink(TMP, link)
        with self.assertRaises(PermissionError):
            web.safe_path("server/evil/gtnh.conf")
        inner = os.path.join(HOME, "server", "toconf")
        if not os.path.islink(inner):
            os.symlink(os.path.join(HOME, "state"), inner)
        with self.assertRaises(PermissionError):
            web.safe_path("server/toconf")

    def test_protected(self):
        self.assertTrue(web.protected(web.ROOT))
        self.assertTrue(web.protected(web.safe_path("server")))
        self.assertFalse(web.protected(web.safe_path("server/config")))


# ------------------------------------------------------ gtnh / gtnh-priv ---
class PrivTests(unittest.TestCase):
    def test_root_calls_gtnh_directly(self):
        with mock.patch.object(web.os, "geteuid", create=True, return_value=0):
            self.assertEqual(web.gtnh_argv("start"), [web.GTNH, "start"])

    def test_non_root_uses_sudo_bridge(self):
        with mock.patch.object(web.os, "geteuid", create=True, return_value=999):
            self.assertEqual(web.gtnh_argv("-y", "rebuild"), ["sudo", "-n", web.GTNH_PRIV, "-y", "rebuild"])

    def test_refused_maps_to_friendly_error(self):
        with mock.patch.object(web, "run", return_value=(64, "gtnh-priv: refused: mods add /tmp/x.jar\n")):
            self.assertEqual(web.gtnh("mods", "add", "/tmp/x.jar"), (64, "akcja niedozwolona"))
        with mock.patch.object(web, "run", return_value=(1, "✘ błąd\n")):
            self.assertEqual(web.gtnh("check"), (1, "✘ błąd\n"))


# -------------------------------------------------------------- end-to-end ---
class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        reset_auth()
        make_users(admin="admin", kuba="operator", ola="viewer")

    def req(self, method, path, body=None, cookie=None, xgtnh=True, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        if xgtnh:
            h["X-GTNH"] = "1"
        if cookie:
            h["Cookie"] = cookie
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            payload = raw
        return r.status, payload, r.getheader("Set-Cookie")

    def login(self, user):
        st, body, sc = self.req("POST", "/api/login", {"username": user, "password": f"{user}-password-123"})
        self.assertEqual(st, 200, body)
        return sc.split(";")[0]

    def test_login_me_logout(self):
        ck = self.login("ola")
        st, body, _ = self.req("GET", "/api/me", cookie=ck)
        self.assertEqual((st, body["user"], body["role"]), (200, "ola", "viewer"))
        self.assertEqual(self.req("POST", "/api/logout", {}, cookie=ck)[0], 200)
        self.assertEqual(self.req("GET", "/api/me", cookie=ck)[0], 401)

    def test_proxy_untrusted_banner(self):
        ck = self.login("admin")
        fwd = {"X-Forwarded-For": "203.0.113.7, evil<script>", "X-Forwarded-Proto": "https"}
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "no", "WEB_PROXY_FROM": ""}):
            self.assertIsNone(self.req("GET", "/api/me", cookie=ck)[1]["proxy_untrusted"])  # bez nagłówków
            st, body, _ = self.req("GET", "/api/me", cookie=ck, headers=fwd)
            self.assertEqual((st, body["proxy_untrusted"]), (200, "127.0.0.1"))  # IP z gniazda
            self.assertNotIn("203.0.113.7", json.dumps(body))  # bez echa nagłówków
            st, body, _ = self.req("GET", "/api/me", cookie=ck, headers={"X-Forwarded-Proto": "https"})
            self.assertEqual(body["proxy_untrusted"], "127.0.0.1")
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "yes", "WEB_PROXY_FROM": "10.0.0.1"}):
            self.assertEqual(self.req("GET", "/api/me", cookie=ck, headers=fwd)[1]["proxy_untrusted"], "127.0.0.1")
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "yes", "WEB_PROXY_FROM": "127.0.0.1"}):
            self.assertIsNone(self.req("GET", "/api/me", cookie=ck, headers=fwd)[1]["proxy_untrusted"])
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "no", "WEB_PROXY_FROM": ""}):
            ck = self.login("kuba")
            self.assertNotIn("proxy_untrusted", self.req("GET", "/api/me", cookie=ck, headers=fwd)[1])

    def test_unauthenticated(self):
        self.assertEqual(self.req("GET", "/api/me")[0], 401)
        self.assertEqual(self.req("GET", "/api/me", cookie="gtnh_session=forged")[0], 401)

    def test_csrf_header_required(self):
        st, body, _ = self.req("POST", "/api/login", {"username": "ola", "password": "ola-password-123"}, xgtnh=False)
        self.assertEqual(st, 403)

    def test_same_error_for_unknown_user_and_bad_password(self):
        a = self.req("POST", "/api/login", {"username": "nobody", "password": "whatever-123"})
        b = self.req("POST", "/api/login", {"username": "ola", "password": "wrong-password"})
        self.assertEqual((a[0], a[1]), (b[0], b[1]))
        self.assertEqual(a[0], 401)

    def test_rate_limit_over_http(self):
        codes = [self.req("POST", "/api/login", {"username": "kuba", "password": "bad"})[0] for _ in range(6)]
        self.assertEqual(codes[-1], 429)
        # blokada konta nie odcina właściciela: poprawne hasło wpuszcza (M1)
        self.assertEqual(self.req("POST", "/api/login", {"username": "kuba", "password": "kuba-password-123"})[0], 200)

    def test_ip_block_is_hard(self):
        web.FAILS["ip:127.0.0.1"] = (10, time.time() + 60, time.time())
        try:
            self.assertEqual(self.req("POST", "/api/login", {"username": "kuba", "password": "kuba-password-123"})[0], 429)
        finally:
            web.FAILS.pop("ip:127.0.0.1", None)

    def test_fails_expire(self):
        web.FAILS["user:stary"] = (9, 0, time.time() - web.FAILS_TTL - 1)
        web.note_fail("user:stary", 5)
        self.assertEqual(web.FAILS["user:stary"][0], 1)
        web.FAILS.pop("user:stary", None)

    def test_role_enforcement(self):
        viewer, op, admin = self.login("ola"), self.login("kuba"), self.login("admin")
        self.assertEqual(self.req("GET", "/api/users", cookie=viewer)[0], 403)
        self.assertEqual(self.req("GET", "/api/users", cookie=op)[0], 403)
        self.assertEqual(self.req("GET", "/api/users", cookie=admin)[0], 200)
        self.assertEqual(self.req("GET", "/api/files", cookie=op)[0], 403)
        self.assertEqual(self.req("GET", "/api/files", cookie=admin)[0], 200)
        self.assertEqual(self.req("POST", "/api/cmd", {"command": "list"}, cookie=viewer)[0], 403)
        # operator nie może akcji admina; walidacja przed uruchomieniem czegokolwiek
        self.assertEqual(self.req("POST", "/api/action", {"action": "rebuild"}, cookie=op)[0], 403)
        self.assertEqual(self.req("POST", "/api/props", {"set": {"motd": "x"}}, cookie=op)[0], 403)

    def test_denied_attempts_are_audited(self):
        viewer = self.login("ola")
        self.req("POST", "/api/props", {"set": {"motd": "x"}}, cookie=viewer)
        for _ in range(50):  # wpis audytu powstaje tuż po wysłaniu odpowiedzi
            entry = next((a for a in web.AUDIT if a["action"] == "props"), None)
            if entry:
                break
            time.sleep(0.02)
        self.assertEqual((entry["user"], entry["ok"]), ("ola", False))

    def test_user_admin_via_api(self):
        admin = self.login("admin")
        st, body, _ = self.req("POST", "/api/users", {"op": "add", "user": "nowy", "role": "operator"}, cookie=admin)
        self.assertEqual(st, 200, body)
        self.assertGreaterEqual(len(body["password"]), 10)
        self.assertNotIn(body["password"], json.dumps(list(web.AUDIT)))
        st, body, _ = self.req("POST", "/api/users", {"op": "delete", "user": "admin"}, cookie=admin)
        self.assertEqual(st, 400)  # nie można usunąć siebie
        ola = self.login("ola")
        self.req("POST", "/api/users", {"op": "reset", "user": "ola"}, cookie=admin)
        self.assertEqual(self.req("GET", "/api/me", cookie=ola)[0], 401)

    def test_own_password_change(self):
        ck = self.login("kuba")
        st, _, _ = self.req("POST", "/api/account/password", {"old_password": "bad", "password": "new-password-789"}, cookie=ck)
        self.assertEqual(st, 400)
        st, _, sc = self.req("POST", "/api/account/password",
                             {"old_password": "kuba-password-123", "password": "new-password-789"}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(self.req("GET", "/api/me", cookie=ck)[0], 401)  # stara sesja wygasła
        self.assertEqual(self.req("GET", "/api/me", cookie=sc.split(";")[0])[0], 200)  # nowa działa

    # --- właściciel (pierwszy admin)
    def test_owner_migration_oldest_active_admin(self):
        users = {}
        for login, created in (("zosia", 300), ("bob", 100), ("ala", 200)):
            web.user_add(users, login, "admin", f"{login}-password-123")
            users[login]["created"] = created
        users["bob"]["disabled"] = True                         # najstarszy, ale wyłączony
        with open(web.USERS_FILE, "w", encoding="utf-8") as f:  # stary plik: bez pola owner
            json.dump({"users": users}, f)
        self.assertTrue(web.migrate_owner())
        with open(web.USERS_FILE, encoding="utf-8") as f:
            saved = json.load(f)["users"]
        self.assertEqual([k for k, v in saved.items() if v.get("owner")], ["ala"])
        self.assertFalse(web.migrate_owner())                   # drugi raz nic do zrobienia
        os.remove(web.USERS_FILE)
        self.assertFalse(web.migrate_owner())                   # setup-pending: brak pliku to nie błąd
        self.assertEqual(web.load_users(), {})
        with open(web.USERS_FILE, "w") as f:
            f.write("{ uszkodzony")
        self.assertFalse(web.migrate_owner())

    def test_owner_protected_from_other_admins(self):
        users = web.load_users()
        self.assertTrue(users["admin"]["owner"])
        web.user_add(users, "drugi", "admin", "drugi-password-123")
        web.save_users(users)
        owner, other = self.login("admin"), self.login("drugi")
        listing = {u["user"]: u for u in self.req("GET", "/api/users", cookie=other)[1]}
        self.assertEqual((listing["admin"]["owner"], listing["drugi"]["owner"]), (True, False))
        for body in ({"op": "role", "user": "admin", "role": "viewer"}, {"op": "disable", "user": "admin"},
                     {"op": "delete", "user": "admin"}, {"op": "reset", "user": "admin"},
                     {"op": "reset", "user": "admin", "password": "przejete-haslo-1"}):
            st, resp, _ = self.req("POST", "/api/users", body, cookie=other)
            self.assertEqual((st, resp["error"]), (403, "konto właściciela może zmienić tylko on sam"), body)
        st, resp, _ = self.req("POST", "/api/users", {"op": "delete", "user": "admin"}, cookie=other,
                               headers={"X-GTNH-Lang": "en"})
        self.assertEqual(resp["error"], "only the owner can change the owner account")
        self.assertEqual(self.req("GET", "/api/me", cookie=owner)[0], 200)   # właściciel nietknięty
        self.assertEqual(web.load_users()["admin"]["role"], "admin")
        # właściciel sam: nie zdegraduje się, nie wyłączy, nie usunie, nie zresetuje bez starego hasła
        for body, code in (({"op": "role", "user": "admin", "role": "operator"}, 403), ({"op": "disable", "user": "admin"}, 400),
                           ({"op": "delete", "user": "admin"}, 400), ({"op": "reset", "user": "admin"}, 400)):
            self.assertEqual(self.req("POST", "/api/users", body, cookie=owner)[0], code, body)
        # ale inne konta (także drugiego admina) zmienia normalnie
        self.assertEqual(self.req("POST", "/api/users", {"op": "role", "user": "drugi", "role": "operator"}, cookie=owner)[0], 200)
        self.assertTrue(web.load_users()["admin"]["owner"])

    def test_password_reset_with_given_password(self):
        owner, ola = self.login("admin"), self.login("ola")
        st, body, _ = self.req("POST", "/api/users", {"op": "reset", "user": "ola", "password": "krotkie"}, cookie=owner)
        self.assertEqual(st, 400)
        self.assertEqual(self.req("GET", "/api/me", cookie=ola)[0], 200)      # nieudana zmiana nic nie psuje
        st, body, _ = self.req("POST", "/api/users", {"op": "reset", "user": "ola", "password": "zadane-haslo-456"}, cookie=owner)
        self.assertEqual((st, body), (200, {"ok": True}))                    # zadane hasło nie wraca w odpowiedzi
        self.assertEqual(self.req("GET", "/api/me", cookie=ola)[0], 401)      # sesje ola wylogowane
        self.assertEqual(self.req("POST", "/api/login", {"username": "ola", "password": "zadane-haslo-456"})[0], 200)
        self.assertNotIn("zadane-haslo-456", json.dumps(list(web.AUDIT)))
        # właściciel zmienia własne hasło (ze starym), bieżąca sesja dostaje nowe ciasteczko
        st, _, sc = self.req("POST", "/api/account/password",
                             {"old_password": "admin-password-123", "password": "nowe-haslo-wlasciciela"}, cookie=owner)
        self.assertEqual(st, 200)
        self.assertEqual(self.req("GET", "/api/me", cookie=sc.split(";")[0])[0], 200)
        self.assertNotIn("nowe-haslo-wlasciciela", json.dumps(list(web.AUDIT)))

    def test_claim_and_init_mark_owner(self):
        os.remove(web.USERS_FILE)
        with mock.patch.object(web, "write_creds"):
            self.assertTrue(web.init_users())
        self.assertTrue(web.load_users()["admin"]["owner"])

    def test_cli_owner_transfer(self):
        users = web.load_users()
        web.user_add(users, "drugi", "admin", "drugi-password-123")
        web.save_users(users)
        with mock.patch("sys.stdout", new=io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(web.cli_user(["owner", "ola"]), 1)            # nie admin
            self.assertEqual(web.cli_user(["owner", "drugi"]), 0)
        u = web.load_users()
        self.assertEqual([k for k, v in u.items() if v.get("owner")], ["drugi"])
        with mock.patch("sys.stdout", new=io.StringIO()):
            self.assertEqual(web.cli_user(["del", "drugi"]), 0)            # konsola bez ograniczeń
        self.assertEqual([k for k, v in web.load_users().items() if v.get("owner")], ["admin"])

    def test_security_headers(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/")
        r = c.getresponse()
        r.read()
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy") or "")
        self.assertIn("manifest-src 'self'", r.getheader("Content-Security-Policy") or "")
        self.assertIn("worker-src 'self'", r.getheader("Content-Security-Policy") or "")
        c.close()

    def get_raw(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", path)
        r = c.getresponse()
        body, hdr = r.read(), {k.lower(): v for k, v in r.getheaders()}
        c.close()
        return r.status, hdr, body

    @staticmethod
    def png_pixels(data):
        """Prosty dekoder naszego PNG (RGBA, filtr 0 w każdym wierszu)."""
        import zlib
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        w, h = struct.unpack(">II", data[16:24])
        raw, pos, idat = b"", 8, b""
        while pos < len(data):
            n, t = struct.unpack(">I4s", data[pos:pos + 8])
            if t == b"IDAT":
                idat += data[pos + 8:pos + 8 + n]
            pos += 12 + n
        raw = zlib.decompress(idat)
        rows = [raw[j * (w * 4 + 1) + 1:(j + 1) * (w * 4 + 1)] for j in range(h)]
        return w, h, lambda x, y: tuple(rows[y][x * 4:x * 4 + 4])

    def test_pwa_files_public_without_login(self):
        """Manifest, ikony i sw.js są publiczne (strona logowania i instalacja), z właściwymi typami."""
        types = {"/manifest.webmanifest": "application/manifest+json", "/sw.js": "text/javascript",
                 "/icon.svg": "image/svg+xml", "/icon-192.png": "image/png", "/icon-512.png": "image/png",
                 "/icon-maskable-512.png": "image/png", "/apple-touch-icon.png": "image/png"}
        self.assertEqual(set(types), set(web.PWA_FILES))
        for path, ct in types.items():
            st, hdr, body = self.get_raw(path)
            self.assertEqual(st, 200, path)
            self.assertTrue(hdr["content-type"].startswith(ct), path)
            self.assertEqual(hdr["x-content-type-options"], "nosniff")
            self.assertTrue(body, path)
        # sw.js i manifest zawsze świeże (aktualizacja panelu), ikony mogą leżeć w cache przeglądarki
        self.assertEqual(self.get_raw("/sw.js")[1]["cache-control"], "no-cache")
        self.assertIn("max-age", self.get_raw("/icon-192.png")[1]["cache-control"])
        self.assertEqual(self.get_raw("/icon.svg")[1]["content-security-policy"], "default-src 'none'")

    def test_pwa_manifest_standalone_with_icons(self):
        st, hdr, body = self.get_raw("/manifest.webmanifest")
        m = json.loads(body)
        self.assertEqual((m["display"], m["start_url"], m["scope"]), ("standalone", "/", "/"))
        self.assertTrue(m["name"] and m["short_name"] and m["theme_color"].startswith("#"))
        sizes = {i["sizes"] for i in m["icons"]}
        self.assertTrue({"192x192", "512x512"} <= sizes)
        self.assertTrue(any(i.get("purpose") == "maskable" for i in m["icons"]))
        for i in m["icons"]:
            st, hdr, data = self.get_raw(i["src"])
            self.assertEqual((st, hdr["content-type"]), (200, i["type"]), i["src"])
            if i["type"] == "image/png":
                w, h, px = self.png_pixels(data)
                self.assertEqual(f"{w}x{h}", i["sizes"])
                self.assertEqual(px(w // 2, h // 2)[:3], (0xff, 0xb3, 0x47))      # środek logo
                corner = px(0, 0)
                if i.get("purpose") == "maskable":
                    self.assertEqual(corner, (0x0d, 0x0e, 0x11, 255))           # pełne tło pod maskę
                else:
                    self.assertEqual(corner[3], 0)                               # przezroczyste rogi
        _, _, data = self.get_raw("/apple-touch-icon.png")
        w, h, px = self.png_pixels(data)
        self.assertEqual((w, px(0, 0)[3]), (180, 255))                           # iOS: bez przezroczystości

    def test_service_worker_caches_shell_only(self):
        _, hdr, body = self.get_raw("/sw.js")
        sw = body.decode()
        self.assertIn("default-src 'self'", hdr["content-security-policy"])
        shell = json.loads(re.search(r"const SHELL = (\[.*?\]);", sw).group(1))
        self.assertIn("/", shell)
        self.assertFalse([p for p in shell if re.match(r"/(api|prism|client)(/|$)", p)])
        skip = re.search(r"const SKIP = /(.*)/;", sw).group(1).replace("\\/", "/")
        for p in ("/api/status", "/api/logfile", "/prism/abc/pack.toml", "/client/info", "/client"):
            self.assertTrue(re.match(skip, p), p)
        self.assertFalse(re.match(skip, "/apidocs"))
        # SKIP sprawdzany przed czymkolwiek innym, a poza powłoką nie ma respondWith
        fetch = sw[sw.index('addEventListener("fetch"'):]
        self.assertLess(fetch.index("SKIP.test"), fetch.index("respondWith"))
        self.assertIn("!SHELL.includes(u.pathname)) return", fetch)
        self.assertIn('r.method !== "GET"', fetch)

    def test_player_stats_api_roles(self):
        self.assertEqual(self.req("GET", "/api/players/stats")[0], 401)
        tmp = tempfile.mkdtemp()
        try:
            logs = os.path.join(tmp, "logs")
            os.makedirs(logs)
            with open(os.path.join(logs, "latest.log"), "w", encoding="utf-8", newline="\n") as f:
                f.write("[10:00:00] [Server thread/INFO]: Ola joined the game\n[11:00:00] [Server thread/INFO]: Ola left the game\n")
            st = web.PlayerStats(os.path.join(tmp, "idx.json"), logs)
            st.refresh()
            with mock.patch.object(web, "PSTATS", st), \
                    mock.patch.object(web, "players_data", return_value={"online": [], "running": False}):
                for user in ("ola", "kuba", "admin"):
                    st_, body, _ = self.req("GET", "/api/players/stats", cookie=self.login(user))
                    self.assertEqual(st_, 200, user)
                    self.assertEqual([p["name"] for p in body["players"]], ["Ola"])
                    self.assertEqual(body["players"][0]["total"], 3600)
                    self.assertNotIn("ip", json.dumps(body).lower().replace("ready", ""))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        with mock.patch.object(web, "PSTATS", None):
            st_, body, _ = self.req("GET", "/api/players/stats", cookie=self.login("ola"))
            self.assertEqual((st_, body["ready"]), (200, False))

    def test_html_links_pwa(self):
        html = read_text(web.HTML_FILE)
        self.assertIn('<link rel="manifest" href="/manifest.webmanifest">', html)
        self.assertIn('navigator.serviceWorker.register("/sw.js")', html)
        self.assertIn("interactive-widget=resizes-content", html)
        for i in ("/icon.svg", "/apple-touch-icon.png"):
            self.assertIn(f'href="{i}"', html)


# ------------------------------------------------------- instancja Prism ---
def make_client_zip(path, ver):
    import zipfile
    top = f"GT New Horizons {ver}"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{top}/instance.cfg", "InstanceType=OneSix\nname=GTNH x\nOverrideMemory=false\niconKey=gtnh_icon\n")
        z.writestr(f"{top}/mmc-pack.json", '{"components": []}')
        z.writestr(f"{top}/patches/org.lwjgl3.json", "{}")
        z.writestr(f"{top}/.minecraft/mods/journeymap-1.7.10-5.2.10-fairplay.jar", b"JM-FAIR")
        z.writestr(f"{top}/.minecraft/mods/gregtech-5.09.51.jar", b"GT")
        z.writestr(f"{top}/.minecraft/config/GregTech/GregTech.cfg", "a=1\n")
        z.writestr(f"{top}/.minecraft/config/with space.cfg", "b=2\n")


class PrismTests(unittest.TestCase):
    VER = "9.9.9"

    @classmethod
    def setUpClass(cls):
        cls.srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        reset_auth()
        web.PRISM_RATE.clear()
        for z in web._PRISM_ZIP.values():
            z.close()
        web._PRISM_ZIP.clear()
        for d in ("state/prism", "overlay/client", "overlay/mods"):
            shutil.rmtree(os.path.join(HOME, d), ignore_errors=True)
        os.makedirs(os.path.join(HOME, "state/prism/cache"))
        os.makedirs(os.path.join(HOME, "overlay/client/mods"))
        os.makedirs(os.path.join(HOME, "overlay/mods"))
        with open(os.path.join(HOME, "state/version"), "w") as f:
            f.write(self.VER)
        make_client_zip(os.path.join(HOME, f"state/prism/cache/GT_New_Horizons_{self.VER}_Java_17-26.zip"), self.VER)
        with open(os.path.join(HOME, "state/prism/cache", web.PACKWIZ_JAR), "wb") as f:
            f.write(b"PACKWIZ")
        self._pw_sha, web.PACKWIZ_SHA256 = web.PACKWIZ_SHA256, hashlib.sha256(b"PACKWIZ").hexdigest()
        self.addCleanup(setattr, web, "PACKWIZ_SHA256", self._pw_sha)
        for rel, data in (("overlay/client/mods/journeymap-1.7.10-5.2.33-unlimited.jar", b"JM-UNL"),
                          ("overlay/mods/serveronly-1.0.jar", b"SRV"),
                          ("overlay/client/mods/zoom-2.0.jar", b"ZOOM")):
            with open(os.path.join(HOME, rel), "wb") as f:
                f.write(data)
        web.prism_save(dict(web.PRISM_DEFAULTS, base_url="http://mc.example:8080",
                            server_addr="mc.example:25588", name="Test Pack"))
        self.log = []
        web.prism_build(self.log.append)
        self.meta = web.prism_meta()
        self.tok = web.prism_settings()["token"]

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body

    def test_mod_key(self):
        self.assertEqual(web.mod_key("mods/journeymap-1.7.10-5.2.33-unlimited.jar"), "journeymap")
        self.assertEqual(web.mod_key("GT5-Unofficial-5.09.51.400.jar"), "gt5-unofficial")
        self.assertEqual(web.mod_key("mods/1.7.10/Baubles-1.0.1.10.jar"), "baubles")

    def test_index_contents(self):
        m = self.meta["map"]
        self.assertIn("mods/journeymap-1.7.10-5.2.33-unlimited.jar", m)       # dodatek klienta
        self.assertNotIn("mods/journeymap-1.7.10-5.2.10-fairplay.jar", m)     # podmieniony z paczki
        self.assertNotIn("mods/serveronly-1.0.jar", m)                        # mody serwera nigdy do klienta
        self.assertIn("mods/zoom-2.0.jar", m)                                 # tylko klient
        self.assertIn("config/with space.cfg", m)
        self.assertEqual(self.meta["replaced"], [["journeymap-1.7.10-5.2.10-fairplay.jar",
                                                  "journeymap-1.7.10-5.2.33-unlimited.jar"]])
        idx = read_text(web.prism_out(web.prism_meta(), "index.toml"))
        self.assertIn('file = "servers.dat"\nhash = ', idx)
        self.assertRegex(idx, r'file = "servers.dat"\nhash = "[0-9a-f]{64}"\npreserve = true')
        pack = read_text(web.prism_out(web.prism_meta(), "pack.toml"))
        self.assertIn(hashlib.sha256(idx.encode()).hexdigest(), pack)
        self.assertIn('forge = "10.13.4.1614"', pack)

    def test_client_files_never_on_server(self):
        self.assertFalse(os.path.exists(os.path.join(HOME, "server", "mods", "zoom-2.0.jar")))

    def test_bootstrap_zip(self):
        import zipfile
        with zipfile.ZipFile(web.prism_out(self.meta, self.meta["file"])) as z:
            names = z.namelist()
            cfg = z.read("Test Pack/instance.cfg").decode()
        self.assertIn("Test Pack/.minecraft/packwiz-installer-bootstrap.jar", names)
        self.assertIn("Test Pack/mmc-pack.json", names)
        self.assertFalse(any("/mods/" in n for n in names))
        self.assertIn(f'PreLaunchCommand="$INST_JAVA" -jar packwiz-installer-bootstrap.jar '
                      f'http://mc.example:8080/prism/{self.tok}/pack.toml', cfg)
        self.assertIn("name=Test Pack", cfg)
        self.assertIn("MaxMemAlloc=8192", cfg)

    def test_servers_dat(self):
        d = web.servers_dat("Serwer", "mc.example:25588")
        self.assertTrue(d.startswith(b"\x0a\x00\x00\x09\x00\x07servers\x0a\x00\x00\x00\x01"))
        self.assertIn(b"\x00\x10mc.example:25588", d)
        self.assertTrue(d.endswith(b"\x00\x00"))

    def test_host_header_is_validated(self):
        d = web.prism_defaults('evil.example";touch /tmp/x;"')
        self.assertNotIn("evil", d["base_url"] + d["server_addr"])
        self.assertIn("mc.example.pl", web.prism_defaults("mc.example.pl:8080")["base_url"])

    def test_packwiz_hash_mismatch_aborts(self):
        jar = os.path.join(HOME, "state/prism/cache", web.PACKWIZ_JAR)
        with open(jar, "wb") as f:
            f.write(b"TAMPERED")
        def fake_download(url, dst, log):
            with open(dst, "wb") as f:
                f.write(b"STILL-WRONG")
        with mock.patch.object(web, "_download", fake_download):
            with self.assertRaises(RuntimeError):
                web.prism_fetch(self.VER, "17", lambda *_: None)
        self.assertFalse(os.path.exists(jar))

    def _auto(self, now=None):
        with mock.patch.object(web, "systemd_show", lambda *a: {"ActiveState": "inactive"}):
            return web.prism_auto_reason(now)

    def _set_version(self, ver, age=600):
        vp = os.path.join(HOME, "state/version")
        with open(vp, "w") as f:
            f.write(ver)
        old = time.time() - age
        os.utime(vp, (old, old))
        self.addCleanup(self._restore_version, vp)

    def _restore_version(self, vp):
        with open(vp, "w") as f:
            f.write(self.VER)

    def test_auto_build_only_on_version_change(self):
        web.JOB.ended = 0
        self._set_version(self.VER)
        self.assertIsNone(self._auto())                      # nic się nie zmieniło
        os.remove(os.path.join(HOME, "overlay/client/mods/zoom-2.0.jar"))
        self.assertIsNone(self._auto())                      # zmiana dodatków: tylko ręcznie
        self._set_version("9.9.10")
        self.assertEqual(self._auto(), ("version", "9.9.10|version"))

    def test_auto_build_waits_for_quiet(self):
        web.JOB.ended = 0
        self._set_version("9.9.10", age=10)                  # wersja dopiero co się zmieniła
        self.assertEqual(self._auto(), "wait")
        self._set_version("9.9.10")
        web.JOB.ended = time.time()                          # zadanie dopiero się skończyło
        self.assertEqual(self._auto(), "wait")
        web.JOB.ended = 0
        with mock.patch.object(web, "systemd_show", lambda *a: {"ActiveState": "activating"}):
            self.assertEqual(web.prism_auto_reason(), "wait")  # trwa gtnh-update.service
        with mock.patch.object(web.JOB, "running", True):
            self.assertEqual(self._auto(), "wait")

    def test_auto_build_respects_setting_and_failure(self):
        web.JOB.ended = 0
        self._set_version("9.9.10")
        s = web.prism_settings()
        s["auto_build"] = False
        web.prism_save(s)
        self.assertIsNone(self._auto())
        s["auto_build"] = True
        web.prism_save(s)
        web.write_atomic(web.prism_path("auto.json"), json.dumps({"failed": "9.9.10|version"}))
        self.assertIsNone(self._auto())                      # ta sama przyczyna nie wraca w pętli
        self._set_version("9.9.11")
        self.assertEqual(self._auto(), ("version", "9.9.11|version"))

    def test_auto_build_on_old_build_format(self):
        web.JOB.ended = 0
        self._set_version(self.VER)
        m = dict(self.meta)
        m.pop("public_file")
        web.write_atomic(web.prism_path("out", "build.json"), json.dumps(m))
        self.assertEqual(self._auto(), ("format", f"{self.VER}|format"))

    def test_server_addr_never_bare_ip_when_https_known(self):
        s = web.prism_settings()
        s["base_url"] = s["server_addr"] = ""
        e = web.prism_effective(s, "https://panel.example.pl")
        self.assertEqual((e["server_addr"], e["base_url"]), ("panel.example.pl", "https://panel.example.pl"))
        web.prism_seen_save("https://panel.example.pl")
        try:
            e = web.prism_effective(s, "10.0.0.5:8080")        # budowa kliknięta spod IP z LAN-u
            self.assertEqual((e["server_addr"], e["base_url"]), ("panel.example.pl", "https://panel.example.pl"))
            s2 = dict(s, server_addr="mc.example.pl")          # ręczne ustawienie zawsze wygrywa
            self.assertEqual(web.prism_effective(s2, "10.0.0.5:8080")["server_addr"], "mc.example.pl")
        finally:
            os.remove(web.prism_path("seen.json"))

    def test_auto_build_runs_and_records(self):
        web.JOB.ended = 0
        self._set_version(self.VER)
        m = dict(self.meta)
        m.pop("public_file")
        web.write_atomic(web.prism_path("out", "build.json"), json.dumps(m))
        with mock.patch.object(web, "systemd_show", lambda *a: {"ActiveState": "inactive"}):
            self.assertEqual(web.prism_auto_tick(), "format")
        for _ in range(100):
            if not web.JOB.running:
                break
            time.sleep(0.05)
        self.assertEqual(web.JOB.rc, 0, web.JOB.output)
        self.assertTrue(web.prism_auto_state()["last"]["ok"])
        self.assertTrue(web.prism_meta().get("public_file"))
        self.assertEqual(web.prism_meta()["base"], "http://mc.example:8080")   # adres z poprzedniej budowy

    # --- wyścigi auto-budowy (C)
    def _out(self):
        return sorted(os.listdir(web.prism_path("out")))

    def test_build_switches_generation_atomically(self):
        g1 = self.meta["gen"]
        self.assertTrue(web.PRISM_GEN.match(g1))
        self.assertEqual(self._out(), ["build.json", g1])
        time.sleep(0.01)
        web.prism_build(self.log.append)
        g2 = web.prism_meta()["gen"]
        self.assertNotEqual(g1, g2)
        self.assertEqual(self._out(), sorted(["build.json", g1, g2]))   # poprzednia zostaje dla trwających synchronizacji
        st, body = self.get(f"/prism/{self.tok}/index.toml")
        self.assertEqual(body.decode(), read_text(web.prism_out(web.prism_meta(), "index.toml")))
        self.assertEqual(self.get(f"/prism/{self.tok}/mods/zoom-2.0.jar"), (200, b"ZOOM"))
        time.sleep(0.01)
        web.prism_build(self.log.append)
        self.assertNotIn(g1, self._out())                                 # starsze sprzątnięte

    def test_failed_build_keeps_old_pack(self):
        g1 = self.meta["gen"]
        with mock.patch.object(web, "servers_dat", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                web.prism_build(self.log.append)
        self.assertEqual(self._out(), ["build.json", g1])                 # bez połówki nowej budowy
        self.assertEqual(web.prism_meta()["gen"], g1)
        self.assertEqual(self.get(f"/prism/{self.tok}/mods/zoom-2.0.jar"), (200, b"ZOOM"))

    def test_restart_mid_build_leftovers_are_recovered(self):
        """Restart panelu w trakcie budowy: niedokończona generacja i resztki starego układu znikają,
        bieżąca budowa jest nietknięta i dalej serwowana."""
        g1, out = self.meta["gen"], web.prism_path("out")
        for d in ("g9999999999999/files/mods", "files.new/mods"):
            os.makedirs(os.path.join(out, d))
        for f in (".boot.zip", ".boot-public.zip"):
            open(os.path.join(out, f), "wb").close()
        web.prism_recover()
        self.assertEqual(self._out(), ["build.json", g1])
        self.assertEqual(self.get(f"/prism/{self.tok}/mods/zoom-2.0.jar"), (200, b"ZOOM"))
        web.write_atomic(os.path.join(out, "build.json"), "{nie json")
        os.makedirs(os.path.join(out, "g9999999999999"))
        web.prism_recover()                                               # nieczytelny build.json: nic nie ruszamy
        self.assertIn(g1, self._out())

    def test_restart_keeps_previous_generation(self):
        """Restart panelu: poprzednia generacja zostaje (trwające synchronizacje), starsze i przerwane znikają."""
        g1 = self.meta["gen"]
        time.sleep(0.01)
        web.prism_build(self.log.append)
        g2 = web.prism_meta()["gen"]
        out = web.prism_path("out")
        os.makedirs(os.path.join(out, "g1000000000"))                     # bardzo stara
        os.makedirs(os.path.join(out, "g9999999999999"))                  # przerwana (nowsza niż bieżąca)
        web.prism_recover()
        self.assertEqual(self._out(), sorted(["build.json", g1, g2]))

    def test_legacy_layout_still_served_then_migrated(self):
        """Build sprzed generacji (pliki wprost w out/) działa do pierwszej przebudowy i jedną dłużej."""
        out, m = web.prism_path("out"), dict(self.meta)
        g1 = m.pop("gen")
        for n in os.listdir(os.path.join(out, g1)):
            os.replace(os.path.join(out, g1, n), os.path.join(out, n))
        os.rmdir(os.path.join(out, g1))
        web.write_atomic(os.path.join(out, "build.json"), json.dumps(m))
        web.prism_recover()
        self.assertIn("files", self._out())
        self.assertEqual(self.get(f"/prism/{self.tok}/mods/zoom-2.0.jar"), (200, b"ZOOM"))
        self.assertEqual(self.get(f"/prism/{self.tok}/{m['file']}")[0], 200)
        web.prism_build(self.log.append)
        self.assertIn("files", self._out())                               # poprzednia (stara) zostaje
        time.sleep(0.01)
        web.prism_build(self.log.append)
        self.assertEqual([n for n in self._out() if not n.startswith("g")], ["build.json"])

    def test_job_end_time_set_with_running_false(self):
        web.JOB.ended = 0
        self.assertTrue(web.JOB.start("t", "t", lambda log: None))
        for _ in range(100):
            with web.JOB.lock:
                if not web.JOB.running:
                    self.assertGreater(web.JOB.ended, 0)            # auto-budowa od razu widzi „świeżo skończone”
                    break
            time.sleep(0.01)
        self.assertEqual(self._auto(), None)              # nic do zrobienia, ale nie przez brak ended
        self._set_version("9.9.10")
        self.assertEqual(self._auto(), "wait")

    def test_manual_build_and_token_blocked_during_auto_build(self):
        ck = None
        make_users(admin="admin")
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/login", json.dumps({"username": "admin", "password": "admin-password-123"}),
                  {"X-GTNH": "1", "Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        ck = r.getheader("Set-Cookie").split(";")[0]
        c.close()

        def post(body):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("POST", "/api/prism", json.dumps(body), {"X-GTNH": "1", "Cookie": ck, "Content-Type": "application/json"})
            r = c.getresponse()
            out = r.status, json.loads(r.read() or b"{}")
            c.close()
            return out
        gate = threading.Event()
        self.assertTrue(web.JOB.start("prism-auto", "Automatyczna budowa paczki klienta", lambda log: gate.wait(5)))
        try:
            self.assertEqual(post({"op": "build"})[0], 409)              # „Zbuduj teraz” w trakcie auto-budowy
            st, body = post({"op": "token"})
            self.assertEqual(st, 409)                                     # zip startowy miałby stary token
            self.assertEqual(web.prism_settings()["token"], self.tok)
        finally:
            gate.set()
            for _ in range(100):
                if not web.JOB.running:
                    break
                time.sleep(0.02)
        self.assertEqual(post({"op": "token"})[0], 200)

    def test_version_change_during_build_rebuilds_later(self):
        """gtnh update (CLI/timer) w trakcie auto-budowy: paczka ma wersję ze startu, kolejny tick buduje nową."""
        real = web.prism_fetch

        def fetch(ver, java, log):
            r = real(ver, java, log)
            self._set_version("9.9.10")                              # aktualizacja wskakuje w połowie budowy
            return r
        with mock.patch.object(web, "prism_fetch", fetch):
            web.prism_build(self.log.append)
        self.assertEqual(web.prism_meta()["version"], self.VER)
        web.JOB.ended = 0
        self._set_version("9.9.10")
        self.assertEqual(self._auto(), ("version", "9.9.10|version"))

    def test_stale_when_effective_address_changes(self):
        st = web.prism_status(True, "mc.example:8080")
        self.assertFalse(st["stale"])
        s = web.prism_settings()
        s["base_url"] = s["server_addr"] = ""
        web.prism_save(s)
        web.prism_build(self.log.append, "127.0.0.1:8080")             # budowa z LAN-u
        self.assertFalse(web.prism_status(True, "127.0.0.1:8080")["stale"])
        st = web.prism_status(True, "https://panel.example.com")      # potem przez zaufane proxy
        self.assertTrue(st["stale"])
        self.assertEqual(st["defaults"]["base_url"], "https://panel.example.com")

    def test_defaults_show_what_build_uses(self):
        s = web.prism_settings()
        s["base_url"] = s["server_addr"] = ""
        web.prism_save(s)
        web.prism_seen_save("https://panel.example.com")
        self.addCleanup(lambda: os.path.exists(web.prism_path("seen.json")) and os.remove(web.prism_path("seen.json")))
        st = web.prism_status(True, "192.168.8.110:8080")
        self.assertEqual((st["defaults"]["base_url"], st["defaults"]["server_addr"]),
                         ("https://panel.example.com", "panel.example.com"))
        self.assertEqual(web.prism_effective(s, "192.168.8.110:8080")["base_url"], st["defaults"]["base_url"])

    def test_manual_build_clears_auto_failure(self):
        web.write_atomic(web.prism_path("auto.json"), json.dumps(
            {"last": {"t": 1, "reason": "version", "version": self.VER, "ok": False, "error": "brak zainstalowanej wersji GTNH"},
             "failed": f"{self.VER}|version"}))
        with mock.patch.object(web, "ui_lang", return_value="en"):
            self.assertEqual(web.prism_status(True)["auto"]["last"]["error"], "no GTNH version installed")
        web.prism_build(self.log.append)
        a = web.prism_auto_state()
        self.assertIsNone(a["failed"])
        self.assertFalse(a["last"]["ok"])
        self.assertTrue(a["last"]["superseded"])

    def test_client_info_reports_public_zip_size(self):
        s = web.prism_settings()
        s["public"] = True
        web.prism_save(s)
        st, body = self.get("/client/info")
        self.assertEqual(st, 200)
        info = json.loads(body)
        st, data = self.get(info["url"])
        self.assertEqual((st, info["size"]), (200, len(data)))
        self.assertNotEqual(self.meta["size"], self.meta["public_size"])

    def test_ports_limited_to_valid_range(self):
        for ok in ("mc.example.com", "mc.example.com:1", "mc.example.com:65535", "a:25565"):
            self.assertTrue(web.PRISM_ADDR.match(ok), ok)
        for bad in ("evil.com:99999", "evil.com:65536", "evil.com:0", "evil.com:00080"):
            self.assertFalse(web.PRISM_ADDR.match(bad), bad)
        self.assertTrue(web.PRISM_BASE.match("https://panel.example.com:8443/gtnh"))
        self.assertFalse(web.PRISM_BASE.match("https://evil.com:99999"))
        web.prism_seen_save("https://evil.com:99999")
        self.assertEqual(web.prism_seen(), "")

    def test_job_log_lines_translated(self):
        with mock.patch.object(web, "ui_lang", return_value="en"):
            for pl, en in (("› Pobieram packwiz-installer-bootstrap", "› Downloading packwiz-installer-bootstrap"),
                           ("  1500 plików paczki…", "  1500 pack files…"),
                           ("✔ Gotowe: 658 plików (0 MB) do synchronizacji, instancja startowa GTNH_2.9.3.zip.",
                            "✔ Done: 658 files (0 MB) to sync, start instance GTNH_2.9.3.zip."),
                           ("› Automatyczna budowa paczki klienta: nowa wersja GTNH 2.9.3",
                            "› Automatic client pack build: new GTNH version 2.9.3"),
                           ("✘ brak zainstalowanej wersji GTNH", "✘ no GTNH version installed"),
                           ("  + mods/zoom-2.0.jar", "  + mods/zoom-2.0.jar")):
                self.assertEqual(web.tr_line(pl), en)
            for line in self.log:                                     # każda linia prawdziwej budowy
                self.assertNotRegex(web.tr_line(line), r"[ąćęłńóśźż]|Pobieram|Gotowe|plików", line)
        self.assertEqual(web.tr_line("› Pobieram x"), "› Pobieram x")    # PL bez zmian

    def test_defaults_from_public_origin(self):
        d = web.prism_defaults("https://panel.example.pl")
        self.assertEqual((d["base_url"], d["server_addr"]), ("https://panel.example.pl", "panel.example.pl"))
        d = web.prism_defaults("http://10.0.0.5:8080")
        self.assertEqual(d["base_url"], "http://10.0.0.5:8080")
        self.assertNotIn("evil", web.prism_defaults('https://evil";x="')["base_url"])

    def test_public_endpoints(self):
        self.assertEqual(self.get(f"/prism/{'x' * len(self.tok)}/pack.toml")[0], 404)
        st, body = self.get(f"/prism/{self.tok}/pack.toml")
        self.assertEqual(st, 200)
        self.assertIn(b"packwiz:1.1.0", body)
        idx = read_text(web.prism_out(web.prism_meta(), "index.toml"))
        for rel, data in (("mods/gregtech-5.09.51.jar", b"GT"), ("config/with%20space.cfg", b"b=2\n"),
                          ("mods/zoom-2.0.jar", b"ZOOM")):
            st, body = self.get(f"/prism/{self.tok}/{rel}")
            self.assertEqual((st, body), (200, data), rel)
            self.assertIn(hashlib.sha256(data).hexdigest(), idx)
        self.assertEqual(self.get(f"/prism/{self.tok}/../../users.json")[0], 404)
        self.assertEqual(self.get(f"/prism/{self.tok}/{self.meta['file']}")[0], 200)

    def test_bad_token_throttled(self):
        for _ in range(10):
            self.get("/prism/nope/pack.toml")
        self.assertEqual(self.get(f"/prism/{self.tok}/pack.toml")[0], 429)

    def test_stale_and_reimport(self):
        self.assertFalse(web.prism_status(True)["stale"])
        with open(os.path.join(HOME, "overlay/client/mods/extra-1.0.jar"), "wb") as f:
            f.write(b"E")
        self.assertTrue(web.prism_status(True)["stale"])
        first = self.meta["boot_changed"]
        web.prism_build(self.log.append)
        self.assertEqual(web.prism_meta()["boot_changed"], first)  # same instancja startowa: bez reimportu
        s = web.prism_settings()
        s["mem_max"] = 10240
        web.prism_save(s)
        time.sleep(1.1)
        web.prism_build(self.log.append)
        self.assertGreater(web.prism_meta()["boot_changed"], first)

    def test_public_mode(self):
        self.assertEqual(self.get("/client/info")[0], 404)          # domyślnie wyłączone
        self.assertEqual(self.get("/client/pack.toml")[0], 404)
        s = web.prism_settings()
        s["public"] = True
        web.prism_save(s)
        web.prism_build(self.log.append)
        st, body = self.get("/client/info")
        self.assertEqual(st, 200)
        info = json.loads(body)
        self.assertEqual(info["file"], "Test_Pack.zip")
        self.assertEqual(self.get(info["url"])[0], 200)
        self.assertEqual(self.get("/client/mods/zoom-2.0.jar"), (200, b"ZOOM"))
        self.assertEqual(self.get("/client/settings.json")[0], 404)  # tylko pliki z indeksu
        self.assertEqual(self.get("/client/../state/version")[0], 404)
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(self.get(info["url"])[1])) as z:
            cfg = z.read("Test Pack/instance.cfg").decode()
        self.assertIn("http://mc.example:8080/client/pack.toml", cfg)
        self.assertNotIn(self.tok, cfg)
        self.assertEqual(self.get(f"/prism/{self.tok}/pack.toml")[0], 200)  # link z tokenem dalej działa
        st, body = self.get(f"/prism/{self.tok}/Test_Pack.zip")
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIn(f"/prism/{self.tok}/pack.toml", z.read("Test Pack/instance.cfg").decode())

    def test_public_zip_never_has_token(self):
        # build z wyłączonym publicznym, potem włączenie bez przebudowy (QA 11)
        s = web.prism_settings()
        s["public"] = True
        web.prism_save(s)
        self.assertFalse(web.prism_status(True)["stale"])
        import io, zipfile
        info = json.loads(self.get("/client/info")[1])
        with zipfile.ZipFile(io.BytesIO(self.get(info["url"])[1])) as z:
            cfg = z.read("Test Pack/instance.cfg").decode()
        self.assertNotIn(self.tok, cfg)
        self.assertIn("/client/pack.toml", cfg)

    def test_request_rate_limit(self):
        with mock.patch.object(web, "PRISM_RATE_MAX", 3):
            web.PRISM_RATE.clear()
            codes = [self.get(f"/prism/{self.tok}/pack.toml")[0] for _ in range(4)]
        web.PRISM_RATE.clear()
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_validation(self):
        old = web.prism_settings()
        for bad in ({"server_addr": "a b"}, {"base_url": "javascript:alert(1)"}, {"mem_min": 9000, "mem_max": 4000},
                    {"java": "11"}):
            with self.assertRaises(web.ApiError, msg=bad):
                web.prism_validate(bad, old)


# ------------------------------------------------- nieczytelne pliki ---
class UnreadableConfigTests(unittest.TestCase):
    """spark zapisuje config.json z prawami 0600: jeden taki plik nie może psuć strony Mody."""

    def setUp(self):
        self.ver = "9.9.9"
        cfg = os.path.join(HOME, "server", "config")
        shutil.rmtree(cfg, ignore_errors=True)
        os.makedirs(os.path.join(cfg, "spark"))
        for rel, data in (("spark/config.json", "{}"), ("ok.cfg", "a=1\n")):
            with open(os.path.join(cfg, rel), "w") as f:
                f.write(data)
        with open(os.path.join(HOME, "state", "version"), "w") as f:
            f.write(self.ver)
        with open(os.path.join(HOME, "state", "config-baseline.sha256"), "w") as f:
            f.write(f"{'0' * 64}  ./config/spark/config.json\n{'0' * 64}  ./config/ok.cfg\n")
        self.secret = os.path.join(cfg, "spark", "config.json")

    def fake_open(self, path, *a, **k):
        if os.path.abspath(path) == os.path.abspath(self.secret):
            raise PermissionError(13, "Permission denied", path)
        return open(path, *a, **k)

    def test_configs_data_skips_unreadable(self):
        with mock.patch.object(web, "open", side_effect=self.fake_open, create=True):
            d = web.configs_data()
        by = {c["path"]: c for c in d["changed"]}
        self.assertTrue(by["config/spark/config.json"].get("unreadable"))
        self.assertIn("config/ok.cfg", by)
        self.assertNotIn("unreadable", by["config/ok.cfg"])

    def test_sha_strict(self):
        with mock.patch.object(web, "open", side_effect=self.fake_open, create=True):
            self.assertIsNone(web._sha(self.secret, False))
            with self.assertRaises(PermissionError):
                web._sha(self.secret)


# ------------------------------------------------------------- poprawki QA ---
class QaRound2Tests(unittest.TestCase):
    def tearDown(self):
        web.REQ.lang = None

    def test_messages_follow_ui_language(self):
        web.REQ.lang = "en"
        self.assertEqual(web.tr_msg("nie ma takiego pliku"), "no such file")
        self.assertEqual(web.tr_msg("za dużo prób — spróbuj za 31 s"), "too many attempts — try again in 31 s")
        self.assertEqual(web.tr_msg("HEAP: nieprawidłowa wartość „banana”; GC: nieznany klucz"),
                         'HEAP: invalid value "banana"; GC: unknown key')
        self.assertEqual(web.tr_msg("coś z gtnh"), "coś z gtnh")
        web.REQ.lang = "pl"
        self.assertEqual(web.tr_msg("nie ma takiego pliku"), "nie ma takiego pliku")

    def test_every_api_error_has_translation(self):
        import re
        with open(os.path.join(REPO, "src", "gtnh-web"), encoding="utf-8") as f:
            src = f.read()
        msgs = set(re.findall(r'ApiError\(\d+, "([^"]+)"', src)) | set(re.findall(r'"error": "([^"]+)"', src))
        web.REQ.lang = "en"
        self.assertEqual([m for m in msgs if m.strip("; ") and web.tr_msg(m) == m], [])

    def test_pack_channel(self):
        self.assertIn("PACK_CHANNEL", web.CONF_KEYS)
        self.assertTrue(web.CONF_CHECK["PACK_CHANNEL"]("beta"))
        self.assertFalse(web.CONF_CHECK["PACK_CHANNEL"]("nightly"))
        for v in ("2.9.0-RC-1", "2.9.0-beta-2", "2.9.3"):
            self.assertTrue(web.VERSION_RE.match(v), v)

    def test_prerelease_client_from_betas(self):
        urls = []
        def fake(url, dst, log):
            urls.append(url)
            raise OSError("404")
        with mock.patch.object(web, "_download", fake), \
                mock.patch.object(web, "prism_cache_file", lambda v, j: None), \
                mock.patch.object(web, "_sha", lambda p, strict=True: web.PACKWIZ_SHA256), \
                mock.patch.object(web.os.path, "isfile", lambda p: True):
            with self.assertRaises(RuntimeError):
                web.prism_fetch("2.9.0-RC-1", "17", lambda *_: None)
        self.assertIn("/Multi_mc_downloads/betas/GT_New_Horizons_2.9.0-RC-1_Java_17-26.zip", urls[0] + urls[1])
        self.assertTrue(any("/Multi_mc_downloads/GT_New_Horizons_2.9.0-RC-1_" in u for u in urls))

    def test_autoupdate_log_drops_journal_placeholders(self):
        out = "-- No entries --\n"
        with mock.patch.object(web, "systemd_show", lambda *a: {}), mock.patch.object(web, "run", lambda *a, **k: (0, out)):
            self.assertEqual(web.autoupdate_info()["log"], [])
        out = "-- Boot 1a2b --\n2026-12-20T04:30:02+01:00 ct gtnh[1]: ✔ GTNH: 2.9.3 — aktualna.\n"
        with mock.patch.object(web, "systemd_show", lambda *a: {}), mock.patch.object(web, "run", lambda *a, **k: (0, out)):
            self.assertEqual(web.autoupdate_info()["log"], ["2026-12-20T04:30:02+01:00 ct gtnh[1]: ✔ GTNH: 2.9.3 — aktualna."])

    def test_autoupdate_info(self):
        def show(unit, *props):
            if unit == "gtnh-update.service":
                return {"Result": "exit-code", "ExecMainStatus": "3", "ActiveState": "inactive",
                        "ExecMainExitTimestamp": "Sun 2026-12-20 04:03:11 CET"}
            return {"ActiveState": "active", "TimersCalendar": "{ OnCalendar=*-*-* 04:00:00 ; next_elapse=x }",
                    "NextElapseUSecRealtime": "Mon 2026-12-21 04:00:00 CET"}
        path = os.path.join(web.CONF["STATE"], "autoupdate-failed")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("2.9.4\n")
        try:
            with mock.patch.object(web, "systemd_show", show), mock.patch.object(web, "run", lambda *a, **k: (1, "")):
                i = web.autoupdate_info()
        finally:
            os.remove(path)
        self.assertTrue(i["enabled"])
        self.assertEqual(i["spec"], "*-*-* 04:00:00")
        self.assertEqual(i["next"], "2026-12-21 04:00")
        self.assertEqual(i["last"], {"at": "2026-12-20 04:03", "ok": False, "status": 3})
        self.assertEqual(i["failed"], "2.9.4")
        self.assertEqual(i["log"], [])

    def test_profile_args(self):
        build = web.ACTIONS["profile"][1]
        self.assertEqual(build("60"), ["profile", "60", "--local"])        # domyślnie zostaje na serwerze
        self.assertEqual(build("120:upload"), ["profile", "120"])
        self.assertEqual(web.ACTIONS["profile-health"][1](""), ["profile", "health"])
        self.assertIn("profile-health", web.OPERATOR_ACTIONS)
        self.assertNotIn("profile", web.OPERATOR_ACTIONS)
        for bad in ("5", "601", "60;rm", "60:local", "-1", "abc"):
            m = web.PROFILE_ARG.match(bad)
            self.assertFalse(m and 10 <= int(m.group(1)) <= 600, bad)

    def test_interrupted_job_survives_restart(self):
        with open(web.JOB_FILE, "w", encoding="utf-8") as f:
            json.dump({"name": "update", "label": "Aktualizacja", "running": True, "rc": None,
                       "started": 1, "output": ["› pobieram"]}, f)
        j = web.Job()
        j.load()
        s = j.summary()
        self.assertEqual((s["name"], s["running"], s["rc"]), ("update", False, web.Job.INTERRUPTED))
        self.assertIn("› pobieram", s["output"])
        with open(web.JOB_FILE, encoding="utf-8") as f:
            self.assertFalse(json.load(f)["running"])
        os.remove(web.JOB_FILE)


class OriginTests(unittest.TestCase):
    def h(self, peer, headers):
        x = web.Handler.__new__(web.Handler)
        x.client_address, x.headers = (peer, 1234), headers
        return x

    HDR = {"Host": "10.0.0.5:8080", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "panel.example.pl"}

    def test_untrusted_forwarded_headers_are_ignored(self):
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "no", "WEB_PROXY_FROM": ""}):
            self.assertEqual(self.h("1.2.3.4", self.HDR).origin(), "10.0.0.5:8080")
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "yes", "WEB_PROXY_FROM": "10.0.0.1"}):
            self.assertEqual(self.h("1.2.3.4", self.HDR).origin(), "10.0.0.5:8080")   # nie z proxy

    def test_trusted_proxy_gives_https_origin(self):
        with mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "yes", "WEB_PROXY_FROM": "10.0.0.1"}):
            self.assertEqual(self.h("10.0.0.1", self.HDR).origin(), "https://panel.example.pl")
            bad = dict(self.HDR, **{"X-Forwarded-Host": 'evil";touch /tmp/x;"'})
            self.assertEqual(self.h("10.0.0.1", bad).origin(), "10.0.0.5:8080")
            self.assertEqual(self.h("10.0.0.1", dict(self.HDR, **{"X-Forwarded-Proto": "gopher"})).origin(), "10.0.0.5:8080")

    def test_seen_origin_only_https(self):
        web.prism_seen_save("http://10.0.0.5:8080")
        self.assertEqual(web.prism_seen(), "")
        web.prism_seen_save("https://panel.example.pl")
        self.assertEqual(web.prism_seen(), "https://panel.example.pl")
        os.remove(web.prism_path("seen.json"))


class UpdatesTests(unittest.TestCase):
    def setUp(self):
        self.state = web.CONF["STATE"]
        os.makedirs(self.state, exist_ok=True)

    def tearDown(self):
        for f in ("update-history", "previous_version"):
            try:
                os.remove(os.path.join(self.state, f))
            except OSError:
                pass

    def write(self, name, text):
        with open(os.path.join(self.state, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_history_missing_file(self):
        self.assertEqual(web.update_history(), [])

    def test_history_parses_and_skips_garbage(self):
        self.write("update-history", "\n".join([
            "1700000000\t2.9.2\t2.9.3\tok\tmanual",
            "garbage line",
            "1700000100\t2.9.3\t2.9.4\tbroken\tauto",          # zły wynik
            "abc\t2.9.3\t2.9.4\tok\tauto",                     # zły czas
            "1700000200\t2.9.3\t2.9.4;rm\tok\tauto",           # zła wersja
            "1700000300\t-\t2.9.0-RC-1\tfail\tauto",
            "1700000400\t2.9.3\t2.9.4\trollback\tauto\textra",  # za dużo pól
            "1700000500\t2.9.4\t2.9.3\trollback\tmanual\r"]))
        h = web.update_history()
        self.assertEqual([x["t"] for x in h], [1700000500, 1700000300, 1700000000])   # najnowsze pierwsze
        self.assertEqual(h[1], {"t": 1700000300, "from": None, "to": "2.9.0-RC-1", "result": "fail", "mode": "auto"})

    def test_history_limit(self):
        self.write("update-history", "".join(f"{1700000000 + i}\t2.9.{i}\t2.9.{i + 1}\tok\tauto\n" for i in range(60)))
        h = web.update_history()
        self.assertEqual(len(h), 10)
        self.assertEqual(h[0]["t"], 1700000059)

    def test_previous_version(self):
        self.assertIsNone(web.previous_version())
        self.write("previous_version", "2.9.2\n")
        bdir = web.CONF["BACKUP_DIR"]
        os.makedirs(bdir, exist_ok=True)
        self.assertIsNone(web.previous_version())              # bez kopii gtnh rollback odmówi
        for n in ("gtnh-20261201-040000-2.9.2-auto.tar.zst", "gtnh-20261201-040000-2.9.21-update.tar.zst"):
            open(os.path.join(bdir, n), "wb").close()
            self.addCleanup(os.remove, os.path.join(bdir, n))
        self.assertIsNone(web.previous_version())              # zła kopia (auto) albo inna wersja
        ok = os.path.join(bdir, "gtnh-20261201-040000-2.9.2-update.tar.zst")
        open(ok, "wb").close()
        self.addCleanup(os.remove, ok)
        self.assertEqual(web.previous_version(), "2.9.2")
        self.write("previous_version", "../../etc")
        self.assertIsNone(web.previous_version())

    def test_action_builders(self):
        self.assertEqual(web.ACTIONS["update-reinstall"][1](""), ["-y", "update", "--reinstall"])
        self.assertEqual(web.ACTIONS["update-reinstall"][1]("2.9.3"), ["-y", "update", "--reinstall", "2.9.3"])
        self.assertEqual(web.ACTIONS["rollback"][1](""), ["-y", "rollback"])
        self.assertFalse({"update-reinstall", "rollback"} & web.OPERATOR_ACTIONS)


class FakeRconServer(threading.Thread):
    """Minimalny serwer RCON jak w MC 1.7.10: typ 3 = login, 2 = komenda, inne = „Unknown request”.
    Przed odpowiedzią na komendę wysyła stary pakiet (z innym numerem), jak po przerwanej komendzie."""

    def __init__(self):
        super().__init__(daemon=True)
        import socket as s
        self.srv = s.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.executed = []

    @staticmethod
    def pkt(pid, typ, body):
        payload = web.struct.pack("<ii", pid, typ) + body.encode() + b"\x00\x00"
        return web.struct.pack("<i", len(payload)) + payload

    def run(self):
        c, _ = self.srv.accept()
        try:
            while True:
                n = web.struct.unpack("<i", web._recv(c, 4))[0]
                d = web._recv(c, n)
                pid, typ = web.struct.unpack("<ii", d[:8])
                body = d[8:-2].decode()
                if typ == 3:
                    c.sendall(self.pkt(pid if body == "pw" else -1, 2, ""))
                elif typ == 2:
                    self.executed.append(body)
                    c.sendall(self.pkt(pid - 7, 0, "Opped otto"))  # stara odpowiedź: musi zostać odrzucona
                    out = "Unknown command. Try /help for a list of commands" if body == "nosuchcmd" else f"ok:{body}"
                    c.sendall(self.pkt(pid, 0, out))
                else:
                    c.sendall(self.pkt(pid, 0, f"Unknown request {typ:x}"))
        except (OSError, ConnectionError, web.struct.error):
            pass
        finally:
            c.close()
            self.srv.close()


class QaFixTests(unittest.TestCase):
    def test_rcon_matches_responses_and_flags_unknown(self):
        fake = FakeRconServer()
        fake.start()
        r = web.Rcon()
        with mock.patch.object(web.Rcon, "config", staticmethod(lambda: ("127.0.0.1", fake.port, "pw"))):
            self.assertEqual(r.cmd("list"), "ok:list")
            ok, out, via = (lambda: (web.UNKNOWN_CMD.match(r.cmd("nosuchcmd")) is None, None, "rcon"))()
            self.assertFalse(ok)
            self.assertEqual(r.cmd("say hi"), "ok:say hi")
        self.assertEqual(fake.executed, ["list", "nosuchcmd", "say hi"])  # każda komenda dokładnie raz
        r._close()

    def test_gtnh_msg_strips_markers(self):
        self.assertEqual(web.gtnh_msg("\u2718 HEAP: invalid value\n"), "HEAP: invalid value")
        self.assertEqual(web.gtnh_msg("! warn\n\u2714 done"), "warn\ndone")

    def test_conf_checks(self):
        bad = {"HEAP": "banana", "GC": "foo", "BACKUP_KEEP": "-5", "WEB_PORT": "99999", "JVM_MODE": "x",
               "RESTART_WARN": "5;rm", "BACKUP_ZSTD_LEVEL": "30"}
        for k, v in bad.items():
            self.assertFalse(web.CONF_CHECK[k](v), (k, v))
        good = {"HEAP": "10G", "GC": "zgc", "BACKUP_KEEP": "14", "WEB_PORT": "8080", "JAVA_VERSION": "25",
                "RESTART_WARN": "300 60 30 10 5", "WEB_BIND": "0.0.0.0"}
        for k, v in good.items():
            self.assertTrue(web.CONF_CHECK[k](v), (k, v))

    def test_lang_passed_to_gtnh(self):
        web.REQ.lang = "pl"
        try:
            with mock.patch.object(web.os, "geteuid", create=True, return_value=999):
                self.assertEqual(web.gtnh_argv("check"), ["sudo", "-n", web.GTNH_PRIV, "--lang", "pl", "check"])
            with mock.patch.object(web.os, "geteuid", create=True, return_value=0):
                self.assertEqual(web.gtnh_argv("check"), ["env", "GTNH_LANG=pl", web.GTNH, "check"])
        finally:
            web.REQ.lang = None

    def test_job_inherits_lang(self):
        seen = []
        web.REQ.lang = "en"
        try:
            job = web.Job()
            job.start("t", "t", lambda log: seen.append(web.ui_lang()))
            for _ in range(100):
                if not job.running:
                    break
                time.sleep(0.01)
        finally:
            web.REQ.lang = None
        self.assertEqual(seen, ["en"])

    def test_sessions_survive_restart(self):
        reset_auth()
        make_users(ola="viewer")
        tok = web.new_session("ola", web.load_users()["ola"]["pw_changed"])
        self.assertNotIn(tok, read_text(web.SESSIONS_FILE))      # na dysku tylko skrót
        web.SESSIONS.clear()                                      # „restart”
        web.load_sessions()
        self.assertEqual(web.session_user(tok), ("ola", "viewer"))
        web.end_session(tok)
        web.SESSIONS.clear()
        web.load_sessions()
        self.assertIsNone(web.session_user(tok))


class ProxyConfTests(unittest.TestCase):
    """Reverse proxy z panelu: walidacja, zapis przez gtnh set, przeładowanie CONF bez restartu."""
    setUpClass = classmethod(EndToEndTests.setUpClass.__func__)
    tearDownClass = classmethod(EndToEndTests.tearDownClass.__func__)
    setUp, req, login = EndToEndTests.setUp, EndToEndTests.req, EndToEndTests.login
    FWD = {"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Proto": "https"}

    def fake_set(self):
        """gtnh set jak w prawdziwym gtnh: podmienia linię KLUCZ="wartość" w gtnh.conf."""
        path = web.CONF_FILE
        before = read_text(path) if os.path.exists(path) else ""

        def restore():
            with open(path, "w", encoding="utf-8") as f:
                f.write(before)
            web.CONF = web.load_conf()
        self.addCleanup(restore)
        calls = []

        def gtnh(*args, timeout=30):
            calls.append(args)
            if args[0] == "set":
                k, v = args[1], args[2]
                lines = [l for l in read_text(path).splitlines() if not l.startswith(k + "=")] if os.path.exists(path) else []
                lines.append(f'{k}="{v}"')
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
            return 0, ""
        return mock.patch.object(web, "gtnh", gtnh), calls

    def test_validation(self):
        ok, bad = web.CONF_CHECK["WEB_PROXY_FROM"], web.CONF_CHECK["WEB_TRUST_PROXY"]
        for v in ("", "192.168.8.195", "10.0.0.1 10.0.0.2", "10.0.0.1,10.0.0.2", "::1 fd00::5"):
            self.assertTrue(ok(v), v)
        for v in ("evil.example", "1.2.3.4;rm -rf /", "1.2.3.999", "10.0.0.0/8", " ".join(f"10.0.0.{i}" for i in range(17))):
            self.assertFalse(ok(v), v)
        self.assertTrue(bad("yes") and bad("no"))
        self.assertFalse(bad("true"))
        self.assertEqual(web.proxy_list("10.0.0.1, 10.0.0.1,10.0.0.2"), ["10.0.0.1", "10.0.0.2"])

    def test_bad_values_never_reach_gtnh(self):
        ck = self.login("admin")
        with mock.patch.object(web, "gtnh", return_value=(0, "")) as g:
            st, body, _ = self.req("POST", "/api/gtnhconf", {"set": {"WEB_PROXY_FROM": "1.2.3.4; reboot"}}, cookie=ck)
            self.assertEqual(st, 400)
            st, body, _ = self.req("POST", "/api/gtnhconf", {"set": {"WEB_TRUST_PROXY": "maybe"}}, cookie=ck)
            self.assertEqual(st, 400)
        g.assert_not_called()

    def test_save_reloads_conf_without_restart(self):
        ck = self.login("admin")
        patcher, calls = self.fake_set()
        with patcher:
            self.assertIsNotNone(self.req("GET", "/api/me", cookie=ck, headers=self.FWD)[1]["proxy_untrusted"])
            st, body, _ = self.req("POST", "/api/gtnhconf", {"set": {"WEB_TRUST_PROXY": "yes",
                                                                    "WEB_PROXY_FROM": "127.0.0.1,127.0.0.1, 10.0.0.9"}}, cookie=ck)
            self.assertEqual(st, 200, body)
        self.assertIn(("set", "WEB_PROXY_FROM", "127.0.0.1 10.0.0.9"), calls)     # zapis w jednej postaci
        self.assertEqual(web.CONF["WEB_TRUST_PROXY"], "yes")
        self.assertIsNone(self.req("GET", "/api/me", cookie=ck, headers=self.FWD)[1]["proxy_untrusted"])
        conn = self.req("GET", "/api/gtnhconf", cookie=ck, headers=self.FWD)
        self.assertEqual(conn[1]["conn"], {"peer": "127.0.0.1", "forwarded": True, "trusted": True})
        self.assertNotIn("203.0.113.7", json.dumps(conn[1]["conn"]))

    def test_trust_this_proxy_button(self):
        patcher, calls = self.fake_set()
        with patcher, mock.patch.dict(web.CONF, {"WEB_TRUST_PROXY": "no", "WEB_PROXY_FROM": "10.0.0.9"}):
            for user in ("kuba", "ola"):                                  # tylko admin
                ck = self.login(user)
                self.assertEqual(self.req("POST", "/api/proxy/trust", {}, cookie=ck, headers=self.FWD)[0], 403)
            ck = self.login("admin")
            st, body, _ = self.req("POST", "/api/proxy/trust", {}, cookie=ck)            # bez nagłówków proxy
            self.assertEqual(st, 400)
            self.assertEqual(calls, [])
            st, body, _ = self.req("POST", "/api/proxy/trust", {}, cookie=ck, headers=self.FWD)
            self.assertEqual(st, 200, body)
        # IP z gniazda dopisane do istniejącej listy, nigdy adres z X-Forwarded-For
        self.assertEqual(calls, [("set", "WEB_PROXY_FROM", "10.0.0.9 127.0.0.1"), ("set", "WEB_TRUST_PROXY", "yes")])
        self.assertEqual((body["proxy_from"], body["trusted"]), ("10.0.0.9 127.0.0.1", True))
        self.assertTrue(self.req("GET", "/api/me", cookie=ck, headers=self.FWD)[1]["proxy_untrusted"] is None)


class MetricsHistoryTests(unittest.TestCase):
    """Trwała historia wykresów: kubełki 1/10 min, zdarzenia, plik na dysku."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="gtnh-hist-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "history.json")
        self.h = web.MetricsHistory(self.path)

    def feed(self, t0, seconds, tps=19.5, rss=8000, players=2, rcon=True):
        for t in range(t0, t0 + seconds, 5):
            self.h.add({"t": t, "cpu": 150.0, "rss": rss, "players": players,
                        "tps": (tps if (t // 5) % 3 == 0 else None) if rcon else None,
                        "mspt": (40.0 if (t // 5) % 3 == 0 else None) if rcon else None})

    def test_minute_buckets_avg_min_max(self):
        t0 = 1_800_000_000 - 1_800_000_000 % 600
        self.h.add({"t": t0, "cpu": 100.0, "rss": 1000, "players": 1, "tps": 20.0, "mspt": 30.0})
        self.h.add({"t": t0 + 5, "cpu": 300.0, "rss": 3000, "players": 3, "tps": 10.0, "mspt": 90.0})
        self.h.flush_open(t0 + 60)
        b = self.h.m1[-1]
        self.assertEqual(b["t"], t0)
        self.assertEqual(b["n"], 2)
        self.assertEqual(b["cpu"], [200.0, 100.0, 300.0])
        self.assertEqual(b["tps"], [15.0, 10.0, 20.0])
        self.assertEqual(b["rss"], [2000, 1000, 3000])

    def test_ten_minute_downsampling(self):
        t0 = 1_800_000_000 - 1_800_000_000 % 600
        self.feed(t0, 600, tps=18.0)
        self.feed(t0 + 600, 60, tps=12.0)              # pierwszy pomiar następnego okna zamyka poprzednie
        self.h.flush_open(t0 + 2000)
        self.assertEqual(len(self.h.m10), 2)
        first = self.h.m10[0]
        self.assertEqual((first["t"], first["n"]), (t0, 120))
        self.assertEqual(first["tps"], [18.0, 18.0, 18.0])
        self.assertEqual(self.h.m10[1]["tps"][0], 12.0)
        self.assertEqual(len(self.h.m1), 11)
        res, pts = self.h.series(86400, now=t0 + 700)
        self.assertEqual(res, 60)
        self.assertEqual(pts[0]["t"], t0 + 30)          # środek kubełka
        self.assertEqual((pts[0]["lo"]["tps"], pts[0]["hi"]["tps"]), (18.0, 18.0))
        res, pts = self.h.series(7 * 86400, now=t0 + 700)
        self.assertEqual((res, len(pts)), (600, 2))

    def test_no_rcon_means_no_tps_but_other_metrics(self):
        t0 = 1_800_000_020
        self.feed(t0, 120, rcon=False)
        self.h.flush_open(t0 + 300)
        for b in self.h.m1:
            self.assertIsNone(b["tps"])
            self.assertIsNone(b["mspt"])
            self.assertIsNotNone(b["rss"])
        res, pts = self.h.series(86400, now=t0 + 300)
        self.assertTrue(all(p["tps"] is None and "tps" not in p["lo"] for p in pts))

    def test_rotation_limits(self):
        t0 = 1_700_000_000 - 1_700_000_000 % 600
        for i in range(web.MetricsHistory.KEEP1 + 50):
            self.h.add({"t": t0 + i * 60, "cpu": 1.0, "rss": 1, "players": 0, "tps": 20.0, "mspt": 1.0})
        self.h.flush_open(t0 + 10 ** 7)
        self.assertEqual(len(self.h.m1), web.MetricsHistory.KEEP1)   # 24 h minutowych
        self.assertEqual(self.h.m1[0]["t"], t0 + 50 * 60)            # najstarsze wypadły
        for i in range(web.MetricsHistory.KEEP10 + 5):
            web._merge(self.h.m10, web._bucket(t0 + i * 600, 1, {}))
        self.assertEqual(len(self.h.m10), web.MetricsHistory.KEEP10)

    def test_size_cap(self):
        t0 = 1_700_000_000
        for i in range(web.MetricsHistory.KEEP1):
            self.h.add({"t": t0 + i * 60, "cpu": 123.4, "rss": 12345, "players": 5, "tps": 19.99, "mspt": 45.67})
        self.h.flush_open(t0 + 10 ** 7)
        with mock.patch.object(web, "HIST_MAX_BYTES", 50_000):
            data = self.h.dump()
        self.assertLessEqual(len(data), 50_000)
        self.assertGreater(len(json.loads(data)["m1"]), 0)

    def test_persists_and_survives_restart(self):
        t0 = 1_800_000_000 - 1_800_000_000 % 600
        self.feed(t0, 180)
        self.h.event("stop", t0 + 200)
        self.h.flush_open(t0 + 10 ** 6)                 # jak SIGTERM
        self.h.save()
        self.assertFalse(self.h.dirty)
        h2 = web.MetricsHistory(self.path)
        h2.load()
        self.assertEqual(list(h2.m1), list(self.h.m1))
        self.assertEqual(list(h2.events), [{"t": t0 + 200, "ev": "stop"}])
        # restart panelu w trakcie kubełka: ten sam początek → scalone, nie zdublowane
        h2.add({"t": t0 + 600 - 5, "cpu": 1.0, "rss": 1, "players": 0, "tps": None, "mspt": None})
        h2.flush_open(t0 + 10 ** 6)
        self.assertEqual(len([b for b in h2.m10 if b["t"] == t0]), 1)

    def test_corrupt_file_is_set_aside(self):
        with open(self.path, "w") as f:
            f.write('{"v":1,"m1":[{"t":1,')
        self.h.load()
        self.assertEqual(len(self.h.m1), 0)
        self.assertTrue(os.path.exists(self.path + ".corrupt"))
        with open(self.path, "w") as f:                 # poprawny JSON, złe wpisy: odrzucone pojedynczo
            json.dump({"v": 1, "m1": [{"t": "x"}, {"t": 5, "n": 1, "tps": [1, 2]}, web._bucket(60, 1, {})],
                       "events": [{"t": 1, "ev": "boom"}, {"t": 2, "ev": "crash"}]}, f)
        h = web.MetricsHistory(self.path)
        h.load()
        self.assertEqual([b["t"] for b in h.m1], [60])
        self.assertEqual(list(h.events), [{"t": 2, "ev": "crash"}])

    def test_events_from_state_changes(self):
        m = web.Metrics()
        m.store = self.h
        p = lambda t: {"t": t, "cpu": 1.0, "rss": 1, "players": 0, "tps": None, "mspt": None}
        m.record(p(100), "active", "running", 42)     # pierwszy pomiar: stan znany, bez zdarzenia
        m.record(p(105), "inactive", "dead", 0)
        m.record(p(110), "active", "running", 43)
        m.record(p(115), "activating", "auto-restart", 0)
        self.assertEqual([e["ev"] for e in self.h.events], ["stop", "start", "crash"])

    def test_api_returns_resolution_points_and_events(self):
        hist = web.MetricsHistory(self.path)
        now = int(time.time())
        hist.add({"t": now - 300, "cpu": 1.0, "rss": 1, "players": 0, "tps": 20.0, "mspt": 5.0})
        hist.flush_open(now)
        hist.event("crash", now - 100)
        with mock.patch.object(web.METRICS, "store", hist), \
                mock.patch.object(web, "update_history", lambda n=10: [{"t": now - 50, "from": "2.9.2", "to": "2.9.3",
                                                                        "result": "ok", "mode": "auto"}]):
            h = web.Handler.__new__(web.Handler)
            sent = {}
            h._send = lambda code, body, *a, **k: sent.update(code=code, body=body)
            h.api_get_metrics({"range": "86400"})
            self.assertEqual(sent["body"]["res"], 60)
            self.assertEqual(len(sent["body"]["points"]), 1)
            self.assertEqual([e["ev"] for e in sent["body"]["events"]], ["crash", "update"])
            h.api_get_metrics({"range": "3600"})
            self.assertEqual(sent["body"]["res"], 5)
            with self.assertRaises(web.ApiError):
                h.api_get_metrics({"range": "abc"})


class QaEndToEndTests(unittest.TestCase):
    """Serwer i logowanie jak w EndToEndTests (bez ponownego uruchamiania jego testów)."""
    setUpClass = classmethod(EndToEndTests.setUpClass.__func__)
    tearDownClass = classmethod(EndToEndTests.tearDownClass.__func__)
    setUp, req, login = EndToEndTests.setUp, EndToEndTests.req, EndToEndTests.login

    def test_metrics_bad_range(self):
        ck = self.login("ola")
        self.assertEqual(self.req("GET", "/api/metrics?range=abc", cookie=ck)[0], 400)
        self.assertEqual(self.req("GET", "/api/metrics?range=60", cookie=ck)[0], 200)

    def test_gtnhconf_rejects_bad_values_before_calling_gtnh(self):
        ck = self.login("admin")
        with mock.patch.object(web, "gtnh", return_value=(0, "")) as g:
            st, body, _ = self.req("POST", "/api/gtnhconf", {"set": {"HEAP": "banana", "WEB_PORT": "99999"}}, cookie=ck)
        self.assertEqual(st, 400)
        self.assertIn("HEAP", body["error"])
        g.assert_not_called()

    def test_mods_pattern_matches_priv(self):
        ck = self.login("admin")
        with mock.patch.object(web, "gtnh", return_value=(0, "")) as g:
            st, _, _ = self.req("POST", "/api/mods", {"op": "disable", "value": "1.7.10/x*"}, cookie=ck)
            self.assertEqual(st, 400)
            g.assert_not_called()
            st, _, _ = self.req("POST", "/api/mods", {"op": "disable", "value": "journeymap*"}, cookie=ck)
            self.assertEqual(st, 200)


    def test_update_actions_validation(self):
        ck = self.login("admin")
        state = web.CONF["STATE"]
        os.makedirs(state, exist_ok=True)
        with mock.patch.object(web.JOB, "start", return_value=True) as js:
            self.assertEqual(self.req("POST", "/api/action", {"action": "update-reinstall", "arg": "2.9.3;rm"}, cookie=ck)[0], 400)
            self.assertEqual(self.req("POST", "/api/action", {"action": "update-reinstall", "arg": "2.9.3"}, cookie=ck)[0], 200)
            self.assertEqual(js.call_args[0][2], ["-y", "update", "--reinstall", "2.9.3"])
            self.assertEqual(self.req("POST", "/api/action", {"action": "rollback", "arg": ""}, cookie=ck)[0], 400)  # brak poprzedniej
            with open(os.path.join(state, "previous_version"), "w") as f:
                f.write("2.9.2")
            bk = os.path.join(web.CONF["BACKUP_DIR"], "gtnh-20261201-040000-2.9.2-update.tar.zst")
            os.makedirs(os.path.dirname(bk), exist_ok=True)
            open(bk, "wb").close()
            self.addCleanup(os.remove, bk)
            try:
                self.assertEqual(self.req("POST", "/api/action", {"action": "rollback", "arg": "2.9.1"}, cookie=ck)[0], 400)
                self.assertEqual(self.req("POST", "/api/action", {"action": "rollback", "arg": ""}, cookie=ck)[0], 200)
                st, body, _ = self.req("GET", "/api/updates", cookie=ck)
                self.assertEqual((st, body["previous"]), (200, "2.9.2"))
            finally:
                os.remove(os.path.join(state, "previous_version"))
        self.assertEqual(self.req("GET", "/api/updates", cookie=self.login("ola"))[0], 403)

    def test_panel_restart_and_stop_are_immediate_for_every_role(self):
        with mock.patch.object(web.JOB, "start", return_value=True) as js:
            for who in ("admin", "kuba"):
                ck = self.login(who)
                for action, want in (("restart", ("restart-now", ["restart", "--now"])), ("stop", ("stop-now", ["stop", "--now"])),
                                     ("restart-now", ("restart-now", ["restart", "--now"])), ("stop-now", ("stop-now", ["stop", "--now"]))):
                    self.assertEqual(self.req("POST", "/api/action", {"action": action}, cookie=ck)[0], 200, (who, action))
                    self.assertEqual((js.call_args[0][0], js.call_args[0][2]), want, (who, action))
            self.assertEqual(self.req("POST", "/api/action", {"action": "restart"}, cookie=self.login("ola"))[0], 403)
        self.assertEqual(web.ACTIONS["restart"][1](""), ["restart"])      # ścieżki z ostrzeżeniem dla graczy: bez zmian
        self.assertEqual(web.ACTIONS["stop"][1](""), ["stop"])


# ------------------------------------------------------- statystyki graczy ---
def lt(y, mo, d, h, mi, s=0):
    return int(time.mktime((y, mo, d, h, mi, s, 0, 0, -1)))


class PlayerStatsTests(unittest.TestCase):
    """Sesje z prawdziwych linii logów GTNH 1.7.10 (latest.log i format Forge z tagiem modułu)."""
    UUID_S = "069a79f4-44e9-4726-a5be-fca90e38aaf5"
    RUN1 = [
        "[20:59:58] [Server thread/INFO]: Starting minecraft server version 1.7.10",
        "[21:00:00] [Server thread/INFO] [FML]: Forge Mod Loader version 7.99.40.1614 for Minecraft 1.7.10 loading",
        "java.lang.RuntimeException: stack trace bez czasu",
        "\tat net.minecraft.Foo.bar(Foo.java:1)",
        "[21:04:59] [User Authenticator #1/INFO]: UUID of player Steve is 069a79f4-44e9-4726-a5be-fca90e38aaf5",
        "[21:05:00] [Server thread/INFO]: Steve[/192.168.1.20:51234] logged in with entity id 4721 at (12.5, 64.0, -3.5)",
        "[21:05:00] [Server thread/INFO]: Steve joined the game",
        "[21:06:10] [Server thread/INFO] [Minecraft/DedicatedServer]: Kuba joined the game",
        "[21:07:00] [Server thread/INFO]: <Kuba> Ola joined the game",
        "[21:07:30] [Server thread/INFO]: [Server] Ola left the game",
        "[21:08:00] [Server thread/INFO]: §eOla§r joined the game",
        "[21:30:00] [Server thread/INFO]: Kuba lost connection: TextComponent{text='Disconnected', siblings=[]}",
        "[21:30:00] [Server thread/INFO]: Kuba left the game",
    ]

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logs = os.path.join(self.tmp, "logs")
        os.makedirs(self.logs)
        self.idx = os.path.join(self.tmp, "state", "players", "index.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def latest(self, lines, mtime):
        p = os.path.join(self.logs, "latest.log")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.utime(p, (mtime, mtime))

    def gz(self, name, lines, mtime):
        p = os.path.join(self.logs, name)
        with gzip.open(p, "wb") as f:
            f.write(("\n".join(lines) + "\n").encode())
        os.utime(p, (mtime, mtime))

    def stats(self):
        st = web.PlayerStats(self.idx, self.logs)
        st.load()
        st.refresh()
        return st

    def sess(self, st, nick):
        return [tuple(x) for x in st.players[nick.lower()]["s"]]

    def test_real_lines_sessions_uuid_and_no_ip(self):
        self.latest(self.RUN1, lt(2026, 12, 20, 21, 31))
        st = self.stats()
        self.assertEqual(self.sess(st, "Kuba"), [(lt(2026, 12, 20, 21, 6, 10), lt(2026, 12, 20, 21, 30))])
        self.assertEqual(st.players["steve"]["uuid"], self.UUID_S)
        self.assertEqual(set(st.cur["open"]), {"steve", "ola"})       # czat i /say nie otwierają ani nie zamykają sesji
        self.assertEqual(st.cur["open"]["ola"][0], lt(2026, 12, 20, 21, 8))
        st.save()
        saved = read_text(self.idx)
        self.assertNotIn("192.168", saved)
        self.assertNotIn("51234", saved)
        self.assertNotIn("logged in", saved)

    def test_midnight_crossing(self):
        lines = ["[23:50:00] [Server thread/INFO]: Steve joined the game",
                 "[23:59:59] [Server thread/INFO]: Saving chunks for level 'World'/Overworld",
                 "[00:20:00] [Server thread/INFO]: Steve left the game"]
        self.latest(lines, lt(2026, 12, 21, 0, 25))
        st = self.stats()
        self.assertEqual(self.sess(st, "Steve"), [(lt(2026, 12, 20, 23, 50), lt(2026, 12, 21, 0, 20))])

    def test_last_line_before_midnight_written_after(self):
        self.latest(["[23:58:00] [Server thread/INFO]: Steve joined the game",
                     "[23:59:00] [Server thread/INFO]: Steve left the game"], lt(2026, 12, 21, 0, 1))
        self.assertEqual(self.sess(self.stats(), "Steve"), [(lt(2026, 12, 20, 23, 58), lt(2026, 12, 20, 23, 59))])

    def test_rotation_resumes_from_offset_without_double_counting(self):
        part = self.RUN1[:8]
        self.latest(part, lt(2026, 12, 20, 21, 6, 30))
        st = self.stats()
        self.assertEqual(set(st.cur["open"]), {"steve", "kuba"})
        st.save()
        # serwer stanął i wystartował: log4j pakuje stary latest.log do gz, nowy latest.log zaczyna się od nowa
        full = self.RUN1 + ["[22:00:00] [Server thread/INFO]: Stopping server",
                            "[22:00:00] [Server thread/INFO]: Steve left the game"]
        self.gz("2026-12-20-1.log.gz", full, lt(2026, 12, 21, 9, 0))
        self.latest(["[09:00:00] [Server thread/INFO]: Starting minecraft server version 1.7.10"], lt(2026, 12, 21, 9, 0, 5))
        st2 = self.stats()                                  # nowy proces panelu, indeks z pliku
        self.assertEqual(self.sess(st2, "Steve"), [(lt(2026, 12, 20, 21, 5), lt(2026, 12, 20, 22, 0))])
        self.assertEqual(self.sess(st2, "Kuba"), [(lt(2026, 12, 20, 21, 6, 10), lt(2026, 12, 20, 21, 30))])
        self.assertEqual(self.sess(st2, "Ola"), [(lt(2026, 12, 20, 21, 8), lt(2026, 12, 20, 22, 0))])
        self.assertEqual(st2.cur["open"], {})
        st2.refresh()                                       # drugi raz nic się nie dubluje
        self.assertEqual(len(st2.players["steve"]["s"]), 1)

    def test_crash_closes_open_sessions_at_last_line(self):
        self.gz("2026-12-19-1.log.gz", ["[18:00:00] [Server thread/INFO]: Steve joined the game",
                                         "[18:40:00] [Server thread/ERROR]: Encountered an unexpected exception",
                                         "[18:40:01] [Server thread/ERROR]: This crash report has been saved to: crash.txt"],
                lt(2026, 12, 20, 8, 0))
        st = self.stats()
        self.assertEqual(self.sess(st, "Steve"), [(lt(2026, 12, 19, 18, 0), lt(2026, 12, 19, 18, 40, 1))])

    def test_stopped_server_closes_live_sessions_in_summary(self):
        self.latest(self.RUN1, lt(2026, 12, 20, 21, 31))
        st = self.stats()
        now = lt(2026, 12, 20, 23, 0)
        off = {p["name"]: p for p in st.summary(now, [], running=False)["players"]}
        self.assertFalse(off["Steve"]["online"])
        self.assertEqual(off["Steve"]["last_seen"], lt(2026, 12, 20, 21, 30))     # ostatnia linia logu
        on = {p["name"]: p for p in st.summary(now, ["Steve", "Ola"], running=True)["players"]}
        self.assertTrue(on["Steve"]["online"])
        self.assertEqual(on["Steve"]["total"], now - lt(2026, 12, 20, 21, 5))

    def test_incremental_reads_only_new_data(self):
        self.gz("2026-12-18-1.log.gz", ["[10:00:00] [Server thread/INFO]: Ola joined the game",
                                         "[11:00:00] [Server thread/INFO]: Ola left the game"], lt(2026, 12, 19, 8, 0))
        self.latest(self.RUN1[:7], lt(2026, 12, 20, 21, 5, 30))
        st = self.stats()
        off1 = st.cur["offset"]
        with open(os.path.join(self.logs, "latest.log"), "a", encoding="utf-8", newline="\n") as f:
            f.write("[21:20:00] [Server thread/INFO]: Steve left the game\n[21:21:00] [Server thread/INFO]: half")  # bez \n
        os.utime(os.path.join(self.logs, "latest.log"), (lt(2026, 12, 20, 21, 21), lt(2026, 12, 20, 21, 21)))
        seen = []
        real = web.pl_scan

        def spy(lines, prev=None):
            lines = list(lines)
            seen.append(lines)
            return real(lines, prev)
        with mock.patch.object(web.gzip, "open", side_effect=AssertionError("gz czytany drugi raz")), \
                mock.patch.object(web, "pl_scan", side_effect=spy):
            st.refresh()
        self.assertEqual(seen, [[b"[21:20:00] [Server thread/INFO]: Steve left the game\n"]])   # tylko nowa, pełna linia
        self.assertEqual(st.cur["offset"], off1 + len("[21:20:00] [Server thread/INFO]: Steve left the game\n"))
        self.assertEqual(self.sess(st, "Steve"), [(lt(2026, 12, 20, 21, 5), lt(2026, 12, 20, 21, 20))])
        self.assertEqual(self.sess(st, "Ola"), [(lt(2026, 12, 18, 10, 0), lt(2026, 12, 18, 11, 0))])

    def test_summary_today_week_hourly(self):
        self.gz("2026-12-10-1.log.gz", ["[10:00:00] [Server thread/INFO]: Ola joined the game",
                                         "[12:00:00] [Server thread/INFO]: Ola left the game"], lt(2026, 12, 11, 8, 0))
        self.latest(["[18:30:00] [Server thread/INFO]: Ola joined the game",
                     "[19:30:00] [Server thread/INFO]: Ola left the game"], lt(2026, 12, 20, 19, 31))
        st = self.stats()
        s = st.summary(lt(2026, 12, 20, 22, 0), [], running=True)
        ola = s["players"][0]
        self.assertEqual((ola["name"], ola["sessions"], ola["total"]), ("Ola", 2, 3 * 3600))
        self.assertEqual((ola["today"], ola["week"]), (3600, 3600))
        self.assertEqual(ola["first_seen"], lt(2026, 12, 10, 10, 0))
        self.assertEqual(len(s["hourly"]), 24)
        days = s["hourly_days"]
        self.assertAlmostEqual(s["hourly"][10], round(1 / days, 3), places=3)
        self.assertAlmostEqual(s["hourly"][18], round(0.5 / days, 3), places=3)
        self.assertEqual(s["hourly"][3], 0)

    def test_old_sessions_folded_into_totals(self):
        self.gz("2026-01-02-1.log.gz", ["[10:00:00] [Server thread/INFO]: Ola joined the game",
                                         "[11:00:00] [Server thread/INFO]: Ola left the game"], lt(2026, 1, 3, 8, 0))
        st = web.PlayerStats(self.idx, self.logs)
        st.refresh(now=lt(2026, 12, 20, 12, 0))
        p = st.players["ola"]
        self.assertEqual((p["s"], p["old"]), ([], [3600, 1]))
        self.assertEqual(st.summary(lt(2026, 12, 20, 12, 0), [], False)["players"][0]["total"], 3600)

    def test_corrupt_index_rebuilt(self):
        os.makedirs(os.path.dirname(self.idx))
        with open(self.idx, "w") as f:
            f.write("{nie json")
        self.latest(self.RUN1, lt(2026, 12, 20, 21, 31))
        st = self.stats()
        self.assertIn("kuba", st.players)
        self.assertTrue(os.path.exists(self.idx + ".corrupt"))



# ------------------------------------------------------------------ kreator ---
class SetupWizardTests(unittest.TestCase):
    setUpClass = classmethod(EndToEndTests.setUpClass.__func__)
    tearDownClass = classmethod(EndToEndTests.tearDownClass.__func__)
    req = EndToEndTests.req
    login = EndToEndTests.login
    CODE = "AB2C-DX9Z"

    def setUp(self):
        reset_auth()
        self.d = tempfile.mkdtemp()
        self.flag = os.path.join(self.d, "setup-pending")
        self.codef = os.path.join(self.d, "setup-code")
        self.state = os.path.join(self.d, "state")
        os.makedirs(os.path.join(self.state, "upload"))
        with open(self.flag, "w") as f:
            f.write("")
        with open(self.codef, "w") as f:
            f.write(hashlib.sha256(b"AB2CDX9Z").hexdigest() + "\n")
        self.patches = [mock.patch.object(web, "SETUP_FLAG", self.flag), mock.patch.object(web, "SETUP_CODE_FILE", self.codef),
                        mock.patch.object(web, "SETUP_FILE", os.path.join(self.d, "setup.json")),
                        mock.patch.dict(web.CONF, {"STATE": self.state})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)
        reset_auth()

    def claim(self, code=None, user="szef", pw="bardzo-tajne-haslo"):
        return self.req("POST", "/api/setup/claim", {"code": code or self.CODE, "user": user, "password": pw})

    # --- flaga i kod
    def test_no_flag_means_no_wizard(self):
        os.remove(self.flag)
        self.assertEqual(self.req("GET", "/api/setup/state")[1], {"pending": False, "claimed": True})
        self.assertEqual(self.claim()[0], 409)
        self.assertFalse(os.path.exists(web.USERS_FILE))

    def test_pending_without_accounts_only_setup_endpoints(self):
        self.assertEqual(self.req("GET", "/api/setup/state")[1], {"pending": True, "claimed": False})
        for path in ("/api/me", "/api/status", "/api/setup/info", "/api/players/stats"):
            self.assertEqual(self.req("GET", path)[0], 401, path)
        self.assertEqual(self.req("POST", "/api/setup/install", {"choices": {}})[0], 401)
        self.assertEqual(self.req("POST", "/api/setup/claim", {"code": self.CODE}, xgtnh=False)[0], 403)   # CSRF

    def test_claim_normalizes_code_creates_admin_once(self):
        st, body, sc = self.claim(code=" ab2c dx9z ")
        self.assertEqual((st, body["role"]), (200, "admin"), body)
        ck = sc.split(";")[0]
        me = self.req("GET", "/api/me", cookie=ck)[1]
        self.assertEqual((me["user"], me["role"], me["setup"]), ("szef", "admin", True))
        self.assertEqual(web.load_users()["szef"]["role"], "admin")
        self.assertTrue(web.load_users()["szef"]["owner"])                # konto z kreatora = właściciel
        self.assertEqual(self.req("GET", "/api/setup/state")[1]["claimed"], True)
        st, body, _ = self.claim(user="drugi")                  # kod zużyty: konto już jest
        self.assertEqual(st, 409)
        self.assertEqual(sorted(web.load_users()), ["szef"])
        self.assertTrue(any(a["action"] == "setup/claim" and a["ok"] for a in web.AUDIT))

    def test_wrong_code_rejected_and_rate_limited(self):
        codes = [self.claim(code="AAAA-BBBB")[0] for _ in range(11)]
        self.assertEqual(codes[0], 401)
        self.assertEqual(codes[-1], 429)
        self.assertEqual(self.claim()[0], 429)                   # blokada IP obejmuje też dobry kod
        self.assertFalse(os.path.exists(web.USERS_FILE))

    def test_missing_or_garbage_code_file(self):
        os.remove(self.codef)
        self.assertEqual(self.claim()[0], 401)
        web.FAILS.clear()
        with open(self.codef, "w") as f:
            f.write("nie-hash")
        self.assertEqual(self.claim()[0], 401)
        self.assertEqual(self.claim(code="")[0], 401)

    def test_bad_account_data_does_not_consume_code(self):
        self.assertEqual(self.claim(pw="krotkie")[0], 400)
        self.assertEqual(self.claim(user="Zły Login")[0], 400)
        self.assertEqual(self.claim()[0], 200)

    def test_start_blocked_while_pending_and_roles(self):
        ck = self.claim()[2].split(";")[0]
        st, body, _ = self.req("POST", "/api/action", {"action": "start"}, cookie=ck)
        self.assertEqual(st, 423, body)
        users = web.load_users()
        web.user_add(users, "ola", "viewer", "ola-password-123")
        web.user_add(users, "kuba", "operator", "kuba-password-123")
        web.save_users(users)
        for who in ("ola", "kuba"):
            c = self.login(who)
            self.assertEqual(self.req("GET", "/api/setup/info", cookie=c)[0], 403, who)
            self.assertEqual(self.req("POST", "/api/setup/install", {"choices": {}}, cookie=c)[0], 403, who)
            self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "start"}, cookie=c)[0], 403, who)
        self.assertEqual(self.req("GET", "/api/setup/info", cookie=ck)[0], 200)

    def test_versions_from_gtnh(self):
        ck = self.claim()[2].split(";")[0]
        with mock.patch.object(web, "gtnh", return_value=(0, "2.8.4\n2.8.3\njunk line\n2.8.0\n")) as g:
            st, body, _ = self.req("GET", "/api/setup/versions?beta=1", cookie=ck)
        self.assertEqual((st, body["versions"]), (200, ["2.8.4", "2.8.3", "2.8.0"]))
        self.assertEqual(g.call_args[0], ("versions", "--beta"))
        with mock.patch.object(web, "gtnh", return_value=(1, "✘ no network")):
            self.assertEqual(self.req("GET", "/api/setup/versions", cookie=ck)[0], 502)

    # --- wybory
    def choices(self, **kw):
        c = {"eula": True, "version": "2.8.4", "heap": "8G",
             "props": {"motd": "Mój serwer", "max-players": "10", "gamemode": "0", "difficulty": "2", "server-port": "25588"},
             "world": {"mode": "new", "seed": "gtnh", "type": "RWG"},
             "whitelist": ["Steve", "Kuba", "steve"], "ops": ["Steve"], "rcon": True,
             "schedule": {"backup": "*-*-* 05:00:00", "update": "off"}}
        c.update(kw)
        return c

    def test_validate_plan(self):
        plan = web.setup_validate(self.choices())
        self.assertEqual(plan["version"], "2.8.4")
        self.assertEqual(plan["conf"], {"HEAP": "8G"})
        self.assertEqual(plan["props"]["level-type"], "RWG")
        self.assertEqual(plan["props"]["server-port"], "25588")
        self.assertEqual(plan["props"]["white-list"], "true")
        self.assertEqual(plan["players"], {"whitelist": ["Steve", "Kuba"], "ops": ["Steve"]})
        plan = web.setup_validate(self.choices(world={"mode": "new", "type": ""}))
        self.assertNotIn("level-type", plan["props"])           # zostaje typ z paczki (rwg2_continents)
        bad = [dict(eula=False), dict(version="latest; rm"), dict(heap="dużo"),
               dict(props={"server-port": "80"}), dict(props={"max-players": "0"}), dict(props={"motd": "a\nb"}),
               dict(world={"mode": "new", "type": "MOON"}), dict(world={"mode": "import", "upload": "x"}),
               dict(whitelist=["zły nick!"]), dict(schedule={"backup": "$(reboot)"}),
               dict(trust_proxy=True, proxy_from=""), dict(trust_proxy=True, proxy_from="nie-ip")]
        for b in bad:
            with self.assertRaises(web.ApiError, msg=str(b)):
                web.setup_validate(self.choices(**b))
        with mock.patch.dict(web.CONF, {"WEB_PORT": "25588"}):
            with self.assertRaises(web.ApiError):
                web.setup_validate(self.choices())

    def test_install_job_sequence(self):
        ck = self.claim()[2].split(";")[0]
        calls, sets = [], []
        srv = os.path.join(self.d, "server")
        os.makedirs(srv)

        def stream(args, log):
            calls.append(tuple(args))
            if args[:2] == ["-y", "update"]:
                with open(os.path.join(self.state, "version"), "w") as f:
                    f.write("2.8.4\n")
            if args == ["setup", "finish"]:
                os.remove(self.flag)
            log("ok")
            return 0
        with mock.patch.object(web, "setup_stream", side_effect=stream), \
                mock.patch.object(web, "gtnh", side_effect=lambda *a, **k: (sets.append(a), (0, "✔ ok"))[1]), \
                mock.patch.object(web, "start_players_apply"), \
                mock.patch.dict(web.CONF, {"SERVER_DIR": srv}):
            st, body, _ = self.req("POST", "/api/setup/install", {"choices": self.choices()}, cookie=ck)
            self.assertEqual(st, 200, body)
            for _ in range(200):
                if not web.JOB.running:
                    break
                time.sleep(0.02)
            self.assertEqual(web.JOB.rc, 0, web.JOB.output)
            p = web.server_props()
        self.assertEqual(calls, [("-y", "update", "2.8.4"), ("eula", "accept"), ("setup", "finish")])
        self.assertIn(("set", "HEAP", "8G"), sets)
        self.assertIn(("schedule", "backup", "*-*-* 05:00:00"), sets)
        self.assertIn(("schedule", "update", "off"), sets)
        self.assertEqual((web.prop_decode(p["motd"]), p["level-seed"], p["level-type"], p["enable-rcon"]), ("Mój serwer", "gtnh", "RWG", "true"))
        self.assertTrue(p["rcon.password"])
        d = web.setup_load()
        self.assertEqual(d["players"], {"whitelist": ["Steve", "Kuba"], "ops": ["Steve"]})
        self.assertTrue(d["finished"])
        self.assertEqual(self.req("POST", "/api/setup/install", {"choices": self.choices()}, cookie=ck)[0], 409)

    def test_players_applied_after_first_start(self):
        web.setup_update(players={"whitelist": ["Steve", "Kuba"], "ops": ["Steve"]}, players_applied=False)
        os.remove(self.flag)
        sent = []
        with mock.patch.object(web.METRICS, "snapshot", return_value=({"ready": True}, [], [])), \
                mock.patch.object(web, "server_cmd", side_effect=lambda c: (sent.append(c), (True, "", "rcon"))[1]):
            web.setup_apply_players(wait=5, poll=0)
            web.setup_apply_players(wait=5, poll=0)              # drugi raz nic: już zrobione
        self.assertEqual(sent, ["whitelist add Steve", "whitelist add Kuba", "op Steve"])
        self.assertTrue(web.setup_load()["players_applied"])

    # --- wysyłka świata
    def test_chunked_upload_resume_and_finish(self):
        ck = self.claim()[2].split(";")[0]
        data = os.urandom(300_000)
        st, body, _ = self.req("POST", "/api/setup/upload", {"op": "start", "name": "moj swiat.tar.zst", "size": len(data)}, cookie=ck)
        self.assertEqual(st, 200, body)
        uid = body["id"]

        def put(off, chunk):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("PUT", f"/api/setup/upload?id={uid}&offset={off}", body=chunk,
                      headers={"X-GTNH": "1", "Cookie": ck, "Content-Length": str(len(chunk))})
            r = c.getresponse()
            out = json.loads(r.read() or b"{}")
            c.close()
            return r.status, out
        self.assertEqual(put(0, data[:100_000]), (200, {"ok": True, "received": 100_000}))
        st, body = put(0, data[:100_000])                        # powtórka po zerwaniu: serwer mówi, skąd wznowić
        self.assertEqual((st, body["received"]), (409, 100_000))
        self.assertEqual(self.req("GET", "/api/setup/info", cookie=ck)[1]["upload"]["received"], 100_000)
        self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "finish", "id": uid}, cookie=ck)[0], 409)
        self.assertEqual(put(100_000, data[100_000:])[0], 200)
        self.assertEqual(put(300_000, b"x")[0], 409)              # nic ponad zadeklarowany rozmiar
        self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "finish", "id": uid}, cookie=ck)[0], 200)
        dst = os.path.join(self.state, "upload", f"world-{uid}.tar.zst")
        self.assertTrue(re.match(r"^world-[A-Za-z0-9._-]{1,100}\.(zip|tgz|tar\.gz|tar\.zst)$", os.path.basename(dst)))
        with open(dst, "rb") as f:
            self.assertEqual(f.read(), data)
        plan = web.setup_validate(self.choices(world={"mode": "import", "upload": uid}))
        self.assertEqual(plan["world"], dst)
        self.assertNotIn("level-seed", plan["props"])

    def test_upload_rejects_bad_files_and_no_space(self):
        ck = self.claim()[2].split(";")[0]
        self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "start", "name": "swiat.rar", "size": 10}, cookie=ck)[0], 400)
        self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": 0}, cookie=ck)[0], 400)
        with mock.patch.object(web, "disk_free", return_value=1000):
            st, body, _ = self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": 1000}, cookie=ck)
        self.assertEqual(st, 507, body)
        st, body, _ = self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": 10}, cookie=ck)
        self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "finish", "id": "0" * 24}, cookie=ck)[0], 404)
        self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "cancel", "id": body["id"]}, cookie=ck)[0], 200)
        self.assertEqual(os.listdir(os.path.join(self.state, "upload")), [])
        st, body, _ = self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": "abc"}, cookie=ck)
        self.assertEqual((st, body["error"]), (400, "nieprawidłowy rozmiar"))

    def test_upload_and_draft_refused_during_install_and_after_finish(self):
        ck = self.claim()[2].split(";")[0]
        st, body, _ = self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": 10}, cookie=ck)
        uid = body["id"]
        with mock.patch.object(web.JOB, "running", True), mock.patch.object(web.JOB, "name", "setup"):
            self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "start", "name": "t.zip", "size": 10}, cookie=ck)[0], 409)
            self.assertEqual(self.req("POST", "/api/setup/upload", {"op": "cancel", "id": uid}, cookie=ck)[0], 409)
        self.assertEqual(web.setup_load()["upload"]["id"], uid)   # poprzednia wysyłka nietknięta
        self.assertEqual(self.req("POST", "/api/setup/draft", {"draft": {"a": 1}}, cookie=ck)[0], 200)
        os.remove(self.flag)
        self.assertEqual(self.req("POST", "/api/setup/draft", {"draft": {"a": 2}}, cookie=ck)[0], 409)
        self.assertEqual(web.setup_load()["draft"], {"a": 1})

    def test_slow_chunk_does_not_block_wizard(self):
        ck = self.claim()[2].split(";")[0]
        uid = self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": 1000}, cookie=ck)[1]["id"]
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            sock.sendall((f"PUT /api/setup/upload?id={uid}&offset=0 HTTP/1.1\r\nHost: x\r\nX-GTNH: 1\r\nCookie: {ck}\r\n"
                          "Content-Length: 1000\r\n\r\n").encode() + b"x" * 10)     # klient „zawisł” w połowie
            time.sleep(0.3)
            t = time.time()
            self.assertEqual(self.req("POST", "/api/setup/draft", {"draft": {"a": 1}}, cookie=ck)[0], 200)
            self.assertLess(time.time() - t, 2)
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)  # drugi pisarz tej samej części: odmowa
            c.request("PUT", f"/api/setup/upload?id={uid}&offset=0", body=b"y" * 10,
                      headers={"X-GTNH": "1", "Cookie": ck, "Content-Length": "10", "Connection": "close"})
            self.assertEqual(c.getresponse().status, 409)
            c.close()
            sock.shutdown(socket.SHUT_WR)                       # klient się rozłącza: serwer zostawia 10 bajtów
            self.assertIn(b" 400 ", sock.recv(4096))
        finally:
            sock.close()
        self.assertEqual(self.req("GET", "/api/setup/info", cookie=ck)[1]["upload"]["received"], 10)

    def test_install_cleans_upload_leftovers_and_log_is_english(self):
        ck = self.claim()[2].split(";")[0]
        self.req("POST", "/api/setup/upload", {"op": "start", "name": "s.zip", "size": 10}, cookie=ck)
        srv = os.path.join(self.d, "server")
        os.makedirs(srv)
        lines = []

        def stream(args, log):
            if args == ["setup", "finish"]:
                os.remove(self.flag)
            return 0
        with mock.patch.object(web, "setup_stream", side_effect=stream), \
                mock.patch.object(web, "gtnh", return_value=(0, "")), \
                mock.patch.object(web, "start_players_apply"), \
                mock.patch.dict(web.CONF, {"SERVER_DIR": srv}):
            web.setup_install(web.setup_validate(self.choices()), lines.append)
            with self.assertRaises(RuntimeError) as e:
                stream_fail = mock.patch.object(web, "setup_stream", return_value=3)
                with stream_fail:
                    web.setup_install(web.setup_validate(self.choices(version="2.8.5")), lines.append)
        self.assertNotIn("upload", web.setup_load())
        self.assertEqual([n for n in os.listdir(os.path.join(self.state, "upload")) if n.endswith(".part")], [])
        lines.append("✘ " + str(e.exception))
        with mock.patch.object(web, "ui_lang", return_value="en"):
            for ln in lines:
                en = web.tr_line(ln)
                self.assertFalse(re.search(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]|nie udało|Instalacja|Gotowe|zapisany", en), en)

    def test_claim_refuses_damaged_users_file(self):
        with open(web.USERS_FILE, "w") as f:
            f.write("{ uszkodzony")
        self.assertEqual(self.claim()[0], 409)
        with open(web.USERS_FILE) as f:
            self.assertEqual(f.read(), "{ uszkodzony")


if __name__ == "__main__":
    unittest.main()
