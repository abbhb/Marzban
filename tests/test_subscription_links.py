"""HTTP and transactional coverage for independent portal subscription links."""

import os
from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from sqlalchemy import select

from app.db import crud, get_db
from app.db.models import PortalAccount, SubscriptionAccessClient, SubscriptionAccessLink
from app.routers import commerce, mgma, subscription
from app.services import subscription_links
from app.services.mgma import (
    MgmaTokenRejected, digest_token, issue_token, regenerate_subscription,
    token_generation_matches, validate_token,
)
from app.utils.jwt import create_admin_token, create_portal_token
from tests.test_mgma import MgmaDatabaseTestCase, TEST_PEPPER
from tests import test_portal_security_http as http_helpers


class SubscriptionLinkTests(MgmaDatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.settings.ttl_seconds = 0
        self.db.commit()
        self.user = self.create_user()
        self.other = self.create_user("bob")
        self.account = PortalAccount(username="alice", hashed_password="unused", proxy_user=self.user)
        self.other_account = PortalAccount(username="bob", hashed_password="unused", proxy_user=self.other)
        self.db.add_all([self.account, self.other_account])
        self.db.commit()
        self.app = FastAPI()
        self.app.include_router(commerce.router)
        self.app.include_router(mgma.router)
        self.app.include_router(subscription.router)
        self.app.dependency_overrides[get_db] = lambda: self.db
        for target, value in (
            ("app.utils.jwt.get_secret_key", TEST_PEPPER),
            ("app.models.user.generate_v2ray_links", []),
            ("app.routers.subscription.generate_subscription", "subscription-config"),
        ):
            mock = patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        hosts = patch("app.xray.hosts", {})
        hosts.start()
        self.addCleanup(hosts.stop)
        self.auth = {"Authorization": "Bearer " + create_portal_token(self.account.id, self.account.username)}
        self.other_auth = {"Authorization": "Bearer " + create_portal_token(self.other_account.id, self.other_account.username)}

    def request(self, method, url, *, auth=None, headers=None, json=None, ip="203.0.113.9"):
        return http_helpers.PortalSecurityHTTPTests.request(
            ip, method, url, payload=json,
            extra_headers={**(auth or {}), **(headers or {})}, application=self.app,
        )

    def create(self, name="My phone", auth=None):
        response = self.request("POST", "/api/portal/subscription-links", auth=auth or self.auth, json={"name": name})
        self.assertEqual(201, response.status_code, response.body.decode())
        self.assertIn("no-store", response.headers["cache-control"])
        return response.json()

    def download(self, link, **kwargs):
        return self.request("GET", link["url"], headers={"User-Agent": "Clash-Verge/2.4.1", **kwargs.pop("headers", {})}, **kwargs)

    def test_multiple_links_survive_reload_and_deleting_one_preserves_the_other(self):
        first, second = self.create("Phone"), self.create("Laptop")
        self.assertNotEqual(first["url"], second["url"])
        self.assertEqual(200, self.download(first).status_code)
        self.assertEqual(200, self.download(second).status_code)
        listed = self.request("GET", "/api/portal/subscription-links", auth=self.auth)
        self.assertEqual({first["id"], second["id"]}, {link["id"] for link in listed.json()})
        self.assertNotIn("url", listed.json()[0])
        revealed = self.request("GET", f'/api/portal/subscription-links/{first["id"]}', auth=self.auth)
        self.assertEqual(first["url"], revealed.json()["url"])
        removed = self.request("DELETE", f'/api/portal/subscription-links/{first["id"]}', auth=self.auth)
        self.assertEqual(204, removed.status_code, removed.body.decode())
        self.assertEqual(b"", removed.body)
        self.assertEqual(404, self.download(first).status_code)
        self.assertEqual(200, self.download(second).status_code)
        self.assertEqual(0, self.db.query(SubscriptionAccessClient).filter_by(link_id=first["id"]).count())

    def test_owner_boundary_admin_tokens_and_cross_user_path(self):
        link = self.create()
        for method in ("GET", "DELETE"):
            response = self.request(method, f'/api/portal/subscription-links/{link["id"]}', auth=self.other_auth)
            self.assertEqual(404, response.status_code)
            self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual([], self.request("GET", "/api/portal/subscription-links", auth=self.other_auth).json())
        for auth in (None, {"Authorization": "Bearer " + create_admin_token("root", is_sudo=True)}):
            self.assertEqual(401, self.request("GET", "/api/portal/subscription-links", auth=auth).status_code)
        wrong_path = link["url"].replace(self.user.subscription_token, self.other.subscription_token)
        self.assertEqual(404, self.request("GET", wrong_path).status_code)
        self.assertEqual(200, self.download(link).status_code)

    def test_client_history_is_per_link_and_includes_explicit_formats_and_aliases(self):
        first, second = self.create("Phone"), self.create("Desktop")
        self.assertEqual(200, self.download(first, headers={"x-hwid": "phone-1", "x-device-os": "iOS", "x-device-model": "iPhone"}).status_code)
        self.assertEqual(200, self.download(first, headers={"x-hwid": "phone-1", "x-device-os": "iOS", "x-device-model": "iPhone"}, ip="198.51.100.8").status_code)
        token = parse_qs(urlsplit(first["url"]).query)["token"][0]
        explicit = f"/sub/{self.user.subscription_token}/clash-meta?token={token}"
        self.assertEqual(200, self.request("GET", explicit, headers={"User-Agent": "mihomo/1.19.0"}).status_code)
        self.assertEqual(200, self.request("GET", f"/sub/mgma/clash?token={token}", headers={"User-Agent": "Clash/1.0"}).status_code)
        self.assertEqual(200, self.download(second, headers={"User-Agent": "Shadowrocket/2.2"}).status_code)
        links = {link["id"]: link for link in self.request("GET", "/api/portal/subscription-links", auth=self.auth).json()}
        clients = links[first["id"]]["clients"]
        self.assertEqual(3, len(clients))
        phone = next(client for client in clients if client["device_id"] == "phone-1")
        self.assertEqual(2, phone["request_count"])
        self.assertEqual("198.51.100.8", phone["last_ip"])
        self.assertEqual("iPhone", phone["device_name"])
        self.assertEqual("iOS", phone["device_os"])
        self.assertTrue(phone["last_seen_at"].endswith("Z"))
        self.assertEqual("clash-meta", next(client for client in clients if client["client_name"] == "mihomo")["client_type"])
        self.assertEqual(["Shadowrocket"], [client["client_name"] for client in links[second["id"]]["clients"]])

    def test_failed_authorization_does_not_record_client_or_trust_forwarded_ip(self):
        link = self.create()
        self.settings.source_mode = "custom"
        self.settings.custom_cidrs = ["203.0.113.0/24"]
        self.db.commit()
        denied = self.download(link, ip="198.51.100.10", headers={"X-Real-IP": "203.0.113.1", "X-Forwarded-For": "203.0.113.1"})
        self.assertEqual(404, denied.status_code)
        self.assertEqual(0, self.db.query(SubscriptionAccessClient).count())
        self.assertEqual(404, self.download(link, headers={"Accept": "text/html"}).status_code)
        self.assertEqual(200, self.download(link, headers={"X-Real-IP": "198.51.100.9"}).status_code)
        self.assertEqual("203.0.113.9", self.db.query(SubscriptionAccessClient).one().last_ip)

    def test_expiry_single_use_and_disabled_users_keep_existing_mgma_policy(self):
        self.settings.ttl_seconds = 30
        self.settings.single_use = True
        self.db.commit()
        first, second = self.create(), self.create()
        self.assertEqual(200, self.download(first).status_code)
        self.assertEqual(404, self.download(first).status_code)
        self.assertEqual(200, self.download(second).status_code)
        third = self.create()
        row = self.db.get(SubscriptionAccessLink, third["id"])
        row.expires_at = datetime.utcnow() - timedelta(seconds=1)
        self.db.commit()
        self.assertEqual(404, self.download(third).status_code)
        self.assertEqual(409, self.request("GET", f'/api/portal/subscription-links/{third["id"]}', auth=self.auth).status_code)
        self.user.status = "disabled"
        self.db.commit()
        self.assertEqual(409, self.request("POST", "/api/portal/subscription-links", auth=self.auth, json={}).status_code)

    def test_tokens_are_encrypted_and_only_revealed_to_the_owner(self):
        link = self.create()
        token = parse_qs(urlsplit(link["url"]).query)["token"][0]
        row = self.db.get(SubscriptionAccessLink, link["id"])
        self.assertNotIn(token, row.encrypted_token)
        self.assertEqual(digest_token(token), row.token_digest)
        self.assertNotIn(token, self.request("GET", "/api/portal/subscription-links", auth=self.auth).body.decode())
        with patch.dict(os.environ, {"MGMA_TOKEN_PEPPER": "another-long-enough-pepper-which-is-not-the-original"}):
            self.assertEqual(404, self.download(link).status_code)
            self.assertEqual(503, self.request("GET", f'/api/portal/subscription-links/{link["id"]}', auth=self.auth).status_code)

    def test_final_generation_check_observes_deletion_from_another_session(self):
        link = self.create()
        token = parse_qs(urlsplit(link["url"]).query)["token"][0]
        self.assertEqual(self.user.id, validate_token(self.db, token, "203.0.113.9").id)
        self.assertTrue(token_generation_matches(self.db, self.user.id, token))
        with self.Session() as concurrent:
            concurrent.delete(concurrent.get(SubscriptionAccessLink, link["id"]))
            concurrent.commit()
        self.assertFalse(token_generation_matches(self.db, self.user.id, token))

    def test_removing_proxy_user_removes_links_and_their_client_records(self):
        link = self.create()
        self.download(link)
        crud.remove_user(self.db, self.user)
        self.assertEqual(0, self.db.query(SubscriptionAccessLink).count())
        self.assertEqual(0, self.db.query(SubscriptionAccessClient).count())

    def test_full_regeneration_removes_all_links_and_client_history_atomically(self):
        first, second = self.create(), self.create()
        self.download(first)
        original = self.user.subscription_token
        with patch.object(self.db, "commit", side_effect=RuntimeError("write failed")):
            with self.assertRaises(RuntimeError):
                regenerate_subscription(self.db, self.user)
        self.db.refresh(self.user)
        self.assertEqual(original, self.user.subscription_token)
        self.assertEqual(2, self.db.query(SubscriptionAccessLink).count())
        self.assertEqual(200, self.download(first).status_code)
        regenerated = regenerate_subscription(self.db, self.user)
        self.assertNotEqual(original, self.user.subscription_token)
        self.assertEqual(0, self.db.query(SubscriptionAccessLink).count())
        self.assertEqual(0, self.db.query(SubscriptionAccessClient).count())
        self.assertEqual(404, self.download(first).status_code)
        self.assertEqual(404, self.download(second).status_code)
        self.assertEqual(self.user.id, validate_token(self.db, regenerated.token, "203.0.113.9").id)

    def test_admin_full_revoke_also_removes_links_and_prevents_alias_access(self):
        link = self.create()
        token = parse_qs(urlsplit(link["url"]).query)["token"][0]
        self.download(link)
        crud.revoke_user_sub(self.db, self.user)
        self.assertEqual(0, self.db.query(SubscriptionAccessLink).count())
        self.assertEqual(0, self.db.query(SubscriptionAccessClient).count())
        self.assertFalse(token_generation_matches(self.db, self.user.id, token))
        self.assertEqual(404, self.request("GET", f"/sub/mgma?token={token}").status_code)

    def test_legacy_grant_remains_visible_and_independently_revocable(self):
        legacy = issue_token(self.db, self.user)
        link = self.create()
        listed = self.request("GET", "/api/portal/subscription-links", auth=self.auth).json()
        old = next(item for item in listed if item["id"] == 0)
        self.assertFalse(old["can_reveal"])
        self.assertEqual(204, self.request("DELETE", "/api/portal/subscription-links/0", auth=self.auth).status_code)
        with self.assertRaises(MgmaTokenRejected):
            validate_token(self.db, legacy.token, "203.0.113.9")
        self.assertEqual(200, self.download(link).status_code)

    def test_client_metadata_is_bounded_and_oldest_reports_are_evicted(self):
        link = self.create()
        with patch.object(subscription_links, "MAX_CLIENTS_PER_LINK", 2):
            for suffix in ("first", "second", "third"):
                self.assertEqual(200, self.download(link, headers={"x-hwid": suffix, "x-device-name": "a" * 300}).status_code)
        clients = self.db.scalars(select(SubscriptionAccessClient)).all()
        self.assertEqual({"second", "third"}, {client.device_id for client in clients})
        self.assertTrue(all(len(client.device_name) == 128 for client in clients))
