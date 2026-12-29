"""Exercise the same cost-preview handshake as the real client in mock API tests."""
from uuid import uuid4


def approved(headers, snapshot):
    return {**headers, "X-Preview-Revision": snapshot["revision"], "X-Request-Id": uuid4().hex}


def start_run(client, headers, json):
    preview = client.post("/api/runs/preview", headers=headers, json=json)
    if preview.status_code != 200:
        return preview
    return client.post("/api/runs", headers=approved(headers, preview.json()), json=json)


def retry_run(client, headers, run_id):
    url = f"/api/runs/{run_id}/retry"
    preview = client.post(url + "-preview", headers=headers)
    if preview.status_code != 200:
        return preview
    return client.post(url, headers=approved(headers, preview.json()))
