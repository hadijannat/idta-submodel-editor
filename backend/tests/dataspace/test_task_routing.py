# SPDX-License-Identifier: MPL-2.0
"""Exercise the API producer separately from a worker that has loaded celery_app."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("magic_import", [True, False])
def test_route_from_fresh_api_thread_and_beat(magic_import):
    # A worker's startup imports celery_app. A freshly started API can dispatch
    # from a pool thread before anyone has run the Magic Import health check.
    probe = """
import os
from concurrent.futures import ThreadPoolExecutor
from app.services.dataspace.tasks import onboard_to_dataspace
from app.services.magic_import.tasks import process_magic_import_job

def submit():
    onboard_to_dataspace.delay("sample")
    process_magic_import_job.delay("sample")

with ThreadPoolExecutor(max_workers=1) as pool:
    pool.submit(submit).result()

from celery_app import celery_app
celery_app.loader.import_default_modules()
for entry in celery_app.conf.beat_schedule.values():
    celery_app.send_task(entry["task"])

with celery_app.connection_for_read() as connection:
    channel = connection.channel()
    def read(queue):
        item = channel.basic_get(queue)
        assert item is not None, queue
        item.ack()
        return item.headers["task"]
    assert read("dataspace") == "dataspace.onboard"
    assert read("dataspace") == "dataspace.health_check_all"
    assert read("magic-import") == "magic_import.process_job"
    if os.environ["MAGIC_IMPORT_ENABLED"] == "true":
        assert read("magic-import") == "magic_import.cleanup_expired"
    assert channel.basic_get("magic-import") is None
    assert channel.basic_get("dataspace") is None
    assert channel.basic_get("celery") is None
for name in celery_app.tasks:
    if name.startswith(("dataspace.", "magic_import.")):
        target = celery_app.amqp.router.route({}, name)["queue"].name
        assert target == ("dataspace" if name.startswith("dataspace.") else "magic-import")
"""
    subprocess.run(
        [sys.executable, "-c", probe],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "ENV": "development",
            "MAGIC_IMPORT_ENABLED": str(magic_import).lower(),
            "CELERY_BROKER_URL": "memory://",
            "CELERY_RESULT_BACKEND": "cache+memory://",
        },
        check=True,
        timeout=30,
    )
