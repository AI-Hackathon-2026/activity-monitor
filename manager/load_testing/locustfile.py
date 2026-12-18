import base64
import hashlib
from random import randint
from urllib.parse import urlsplit
from uuid import uuid4

from locust import HttpUser, task, tag
from locust.clients import HttpSession


class AppUser(HttpUser):
    def on_start(self):
        # Keep backend cookies/auth separate from requests to the signed S3 URL.
        self.storage_client = HttpSession(
            base_url="", request_event=self.environment.events.request, user=self
        )

    def on_stop(self):
        self.storage_client.close()

    @tag("read")
    @task
    def get_classes(self):
        # /api/v1/files/?class_name=Calculus%201&week=3
        payload = {"class_name": f"Calculus {randint(1, 10)}", "week": randint(1, 17)}
        self.client.get("/api/v1/files/", params=payload)

    @tag("write")
    @task
    def add_class_docs(self):
        upload_id = uuid4().hex
        class_name = f"Calculus {randint(1, 10)}"
        week = randint(1, 17)
        content = (
            (
                f"# Load-test assignment\n\nClass: {class_name}\nWeek: {week}\n"
                f"Upload: {upload_id}\n\nSmall test document.\n"
            )
            .encode()
            .ljust(1024, b" ")
        )
        payload = {
            "class_name": class_name,
            "week": week,
            "filename": f"assignment{upload_id}.md",
            "checksum": base64.b64encode(hashlib.sha256(content).digest()).decode(),
        }
        with self.client.post(
            "/api/v1/uploads/",
            json=payload,
            headers={"Idempotency-Key": str(uuid4())},
            timeout=30,
            catch_response=True,
        ) as response:
            if not 200 <= response.status_code < 300:
                response.failure(
                    f"Upload initiation failed (HTTP {response.status_code})"
                )
                return
            try:
                upload = response.json()
                if (
                    upload["method"] != "PUT"
                    or urlsplit(upload["url"]).scheme not in ("http", "https")
                    or not isinstance(upload["headers"], dict)
                ):
                    raise ValueError("Invalid upload response")
            except (ValueError, KeyError, TypeError):
                response.failure(
                    "Backend returned an invalid presigned upload response"
                )
                return

        with self.storage_client.put(
            upload["url"],
            data=content,
            headers=upload["headers"],
            name="S3 upload",
            timeout=30,
            allow_redirects=False,
            catch_response=True,
        ) as response:
            if not 200 <= response.status_code < 300:
                response.failure(f"S3 upload failed (HTTP {response.status_code})")
                return

        # Only finalized files appear in the read task's stored-only listings.
        with self.client.post(
            "/api/v1/uploads/complete",
            json={
                "class_name": class_name,
                "week": week,
                "filename": payload["filename"],
                "size": len(content),
            },
            timeout=30,
            catch_response=True,
        ) as response:
            if not 200 <= response.status_code < 300:
                response.failure(
                    f"Upload finalization failed (HTTP {response.status_code})"
                )
                return
            try:
                if response.json()["status"] != "stored":
                    raise ValueError("Upload not stored")
            except (ValueError, KeyError, TypeError):
                response.failure("Backend did not confirm the stored upload")
