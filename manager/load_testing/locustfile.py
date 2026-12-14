from random import randint
from uuid import uuid4

from locust import HttpUser, task, tag


class AppUser(HttpUser):
    @tag("read")
    @task
    def get_classes(self):
        # /api/v1/files/?class_name=Calculus%201&week=3
        payload = {"class_name": f"Calculus {randint(1, 10)}", "week": randint(1, 17)}
        self.client.get("/api/v1/files/", params=payload)

    @tag("write")
    @task
    def add_class_docs(self):
        payload = {
            "class_name": f"Calculus {randint(1, 10)}",
            "week": randint(1, 17),
            "filename": f"assignment{uuid4().hex}.md",
            "checksum": "LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ=",
        }
        self.client.post(
            "/api/v1/uploads/",
            json=payload,
            headers={"Idempotency-Key": str(uuid4())},
        )
