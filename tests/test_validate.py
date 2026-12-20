from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient


def _valid_record(**overrides) -> dict:
    base = {
        "record_id": "REC-1001",
        "customer_id": "CUST-4821",
        "event_type": "order_created",
        "amount": "149.99",
        "currency": "USD",
        "event_timestamp": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
        "discount_amount": "10.00",
        "email": "Alice.Smith@Example.COM ",
    }
    base.update(overrides)
    return base


def test_validate_single_valid_record(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post("/v1/validate", headers=auth_headers, json={"record": _valid_record()})
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["errors"] == []
    assert body["normalized_record"]["email"] == "alice.smith@example.com"


def test_validate_single_rejects_discount_gt_amount(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    record = _valid_record(amount="50.00", discount_amount="75.00")
    response = client.post("/v1/validate", headers=auth_headers, json={"record": record})
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert any("discount_amount cannot exceed amount" in e["message"] for e in body["errors"])


def test_validate_single_rejects_refund_with_discount(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    record = _valid_record(event_type="refund_issued", discount_amount="5.00")
    response = client.post("/v1/validate", headers=auth_headers, json={"record": record})
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert any("refund_issued" in e["message"] for e in body["errors"])


def test_validate_single_rejects_naive_and_future_timestamp(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    naive = _valid_record(event_timestamp="2025-01-01T12:00:00")
    res_naive = client.post("/v1/validate", headers=auth_headers, json={"record": naive})
    assert res_naive.json()["valid"] is False

    future = _valid_record(
        event_timestamp=(datetime.now(UTC) + timedelta(hours=1)).isoformat()
    )
    res_future = client.post("/v1/validate", headers=auth_headers, json={"record": future})
    assert res_future.json()["valid"] is False


def test_validate_single_forbids_extra_fields(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    record = _valid_record(unexpected_field="boom")
    response = client.post("/v1/validate", headers=auth_headers, json={"record": record})
    body = response.json()
    assert body["valid"] is False
    assert body["errors"][0]["field"] == "unexpected_field"


def test_validate_batch_mixed_results(client: TestClient, auth_headers: dict[str, str]) -> None:
    payload = {
        "records": [
            _valid_record(record_id="REC-1"),
            _valid_record(record_id="REC-2", customer_id="BAD-ID", email="not-an-email"),
        ]
    }
    response = client.post("/v1/validate/batch", headers=auth_headers, json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["valid_count"] == 1
    assert body["invalid_count"] == 1
    assert body["results"][0]["valid"] is True
    assert body["results"][1]["valid"] is False
    assert len(body["results"][1]["errors"]) == 2


def test_validate_batch_enforces_max_size(client: TestClient, auth_headers: dict[str, str]) -> None:
    payload = {"records": [_valid_record(record_id=f"REC-{i}") for i in range(4)]}
    response = client.post("/v1/validate/batch", headers=auth_headers, json=payload)
    assert response.status_code == 400
