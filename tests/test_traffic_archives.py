"""Exercise the sudo archive catalog and snapshot without opening another user's files."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import get_db
from app.models.admin import Admin
from app.routers import traffic_diagnostics as routes
from app.services.traffic_archives import archive_snapshot, stream_snapshot


class TrafficArchivesTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.other = self.root / "remote"
        self.other.mkdir(mode=0o700)
        self.capture_id = "a" * 32
        self.log = self.write_archive(self.root, "7", "7.alice", "panel")
        self.write_archive(self.other, "8", "8.bob", "HY03")
        application = FastAPI()
        application.include_router(routes.router)
        application.dependency_overrides[get_db] = lambda: object()
        self.client = TestClient(application)
        mocks = [
            patch.object(routes, "TRAFFIC_DIAGNOSTICS_ARCHIVE_DIRS", (str(self.root), str(self.other))),
            patch.object(Admin, "get_admin", side_effect=lambda token, db: (
                SimpleNamespace(is_sudo=token == "sudo") if token in ("sudo", "admin") else None
            )),
        ]
        for mock in mocks:
            mock.start()
            self.addCleanup(mock.stop)

    def write_archive(self, root, user_id, identity, node):
        folder = root / user_id
        folder.mkdir(mode=0o700)
        log = folder / f"{self.capture_id}.jsonl"
        common = {
            "version": 1, "timestamp": "2026-12-05T09:00:00.123456789Z",
            "capture_id": self.capture_id, "identity": identity, "node": node,
        }
        log.write_text("\n".join(json.dumps({**common, **row}) for row in (
            {"event": "capture_started"},
            {"event": "request", "target": "udp:im.qq.com:443"},
        )) + "\n", encoding="utf-8")
        log.chmod(0o600)
        return log

    def get(self, suffix, token="sudo", **params):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.get(f"/api/traffic-diagnostics/archives{suffix}", headers=headers, params=params)

    def test_sudo_filters_catalog_and_reads_archive(self):
        response = self.get("", search="hy03", limit=1)
        self.assertEqual(200, response.status_code)
        self.assertEqual(1, response.json()["total"])
        self.assertEqual("8.bob", response.json()["archives"][0]["identity"])
        self.assertEqual(1, response.json()["archives"][0]["source"])
        response = self.get(f"/0/7/{self.capture_id}")
        self.assertEqual(200, response.status_code)
        self.assertEqual(self.log.read_bytes(), response.content)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(str(self.log.stat().st_size), response.headers["content-length"])

    def test_no_access_for_other_admins_or_arbitrary_paths(self):
        for path in ("", f"/0/7/{self.capture_id}"):
            self.assertEqual(401, self.get(path, token=None).status_code)
            self.assertEqual(403, self.get(path, token="admin").status_code)
        self.assertEqual(404, self.get(f"/9/7/{self.capture_id}").status_code)
        self.assertEqual(404, self.get("/0/7/capture.json").status_code)

    def test_rejects_links_and_files_with_wrong_identity(self):
        wrong_id = "b" * 32
        (self.log.parent / f"{wrong_id}.jsonl").symlink_to(self.log)
        (self.root / "9").symlink_to(self.log.parent, target_is_directory=True)
        self.write_archive(self.root, "10", "99.someone", "wrong-directory")
        self.assertEqual(404, self.get(f"/0/7/{wrong_id}").status_code)
        self.assertEqual(404, self.get(f"/0/9/{self.capture_id}").status_code)
        self.assertEqual(404, self.get(f"/0/10/{self.capture_id}").status_code)
        self.assertEqual(2, self.get("").json()["total"])

    def test_stream_ends_at_snapshot_when_capture_grows(self):
        original = self.log.read_bytes()
        stream, size = archive_snapshot((str(self.root),), 0, "7", self.capture_id)
        with self.log.open("ab") as output:
            output.write(b"new record\n")
        self.assertEqual(original, b"".join(stream_snapshot(stream, size)))
        self.assertTrue(stream.closed)
