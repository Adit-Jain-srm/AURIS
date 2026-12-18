from __future__ import annotations

import uuid

from app.models import Run, RunStatus


def test_calculation_endpoints_are_run_scoped_and_idempotent(client) -> None:
    services = client.app.state.services
    with services.session_factory() as session:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.commit()
        run_id = run.id

    first = client.post(f"/api/runs/{run_id}/calculations")
    assert first.status_code == 200
    records = first.json()
    assert len(records) == 19
    assert all(record["calculation_status"] == "blocked" for record in records)
    assert all(record["blocking_reasons"] for record in records)
    assert all(record["revision"] == 1 for record in records)
    assert all(record["freshness_status"] == "fresh" for record in records)

    second = client.post(f"/api/runs/{run_id}/calculations")
    assert second.status_code == 200
    assert {record["id"] for record in second.json()} == {record["id"] for record in records}
    fetched = client.get(f"/api/runs/{run_id}/metrics")
    assert fetched.status_code == 200
    assert len(fetched.json()) == 19
    assert client.get(f"/api/runs/{uuid.uuid4()}/metrics").status_code == 404
