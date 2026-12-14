"""Integration tests against a running Compose stack; standard library only."""

import json
import os
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4


BASE_URL = os.environ.get("TEST_BASE_URL", "http://localhost:8080")


def request(path, method="GET", data=None, headers=None):
    url = path if path.startswith("http") else BASE_URL + path
    with urlopen(
        Request(url, data=data, method=method, headers=headers or {}), timeout=20
    ) as response:
        return response.read()


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    return json.loads(request(path, method, data, {"Content-Type": "application/json"}))


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.class_name = f"test-{uuid4()}"

    def start(self, **overrides):
        metadata = {
            "class_name": self.class_name,
            "week": 1,
            "is_assignment": False,
            "student_name": "Test Student",
            "filename": "work.txt",
            "size": 5,
            **overrides,
        }
        return api("/api/uploads", "POST", metadata)

    def listing(self):
        query = urlencode({"class_name": self.class_name, "week": 1})
        return api(f"/api/files?{query}")

    def test_upload_finalize_retry_and_immutable_download(self):
        for assignment in (False, True):
            with self.subTest(assignment=assignment):
                upload = self.start(is_assignment=assignment, filename="résumé.txt")
                request(upload["upload_url"], "PUT", b"hello")
                path = f"/api/uploads/{upload['id']}/complete"
                first = api(path, "POST")
                self.assertEqual(first["status"], "ready")
                self.assertEqual(api(path, "POST"), first)
                self.assertEqual(
                    first["student_name"], "" if assignment else "Test Student"
                )
                # The signed PUT still works, but downloads remain pinned to the original version.
                request(upload["upload_url"], "PUT", b"other")
                downloaded = request(f"/api/files/{upload['id']}/download")
                self.assertEqual(downloaded, b"hello")
        self.assertEqual(len(self.listing()), 2)

    def test_pending_upload_is_hidden_and_cannot_be_downloaded(self):
        upload = self.start()
        self.assertEqual(self.listing(), [])
        with self.assertRaises(HTTPError) as error:
            api(f"/api/uploads/{upload['id']}/complete", "POST")
        self.assertEqual(error.exception.code, 409)
        with self.assertRaises(HTTPError) as error:
            request(f"/api/files/{upload['id']}/download")
        self.assertEqual(error.exception.code, 404)

    def test_wrong_size_cannot_be_published(self):
        upload = self.start()
        with self.assertRaises(HTTPError) as error:
            request(upload["upload_url"], "PUT", b"too large")
        self.assertEqual(error.exception.code, 403)
        with self.assertRaises(HTTPError) as error:
            api(f"/api/uploads/{upload['id']}/complete", "POST")
        self.assertEqual(error.exception.code, 409)
        self.assertEqual(self.listing(), [])

    def test_invalid_metadata(self):
        for override in (
            {"student_name": "   "},
            {"class_name": "   "},
            {"week": 0},
            {"week": 54},
            {"size": 0},
            {"size": 10**12},
        ):
            with self.subTest(override=override), self.assertRaises(HTTPError) as error:
                self.start(**override)
            self.assertEqual(error.exception.code, 422)

    def test_browser_upload_preflight(self):
        upload = self.start()
        url = upload["upload_url"]
        with urlopen(
            Request(
                url,
                method="OPTIONS",
                headers={
                    "Origin": BASE_URL,
                    "Access-Control-Request-Method": "PUT",
                    "Access-Control-Request-Headers": "content-type",
                },
            ),
            timeout=10,
        ) as response:
            self.assertIn(
                response.headers["Access-Control-Allow-Origin"], (BASE_URL, "*")
            )
            self.assertIn("PUT", response.headers["Access-Control-Allow-Methods"])


if __name__ == "__main__":
    unittest.main()
