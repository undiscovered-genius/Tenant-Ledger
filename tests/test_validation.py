import pytest

ROW = {
    "external_id": "v-1",
    "client_ref": "C001",
    "type": "deposit",
    "amount": "10.00",
    "currency": "USD",
    "effective_date": "2026-03-15",
}


@pytest.mark.parametrize("value", [0, 1773532800, "0", None, "15/03/2026"])
def test_only_iso_date_strings_are_accepted(client, keys, value):
    body = {"rows": [{**ROW, "effective_date": value}]}
    response = client.post("/transactions/batch", json=body, headers=keys["a"])
    assert response.json()["results"][0]["status"] == "rejected"


def test_oversized_ids_are_a_client_error(client, keys):
    huge = 10**20
    response = client.post(
        f"/transactions/{huge}/reverse", json={"reason": "typo"}, headers=keys["a"]
    )
    assert response.status_code == 422
    assert client.get(f"/audit?after_id={huge}", headers=keys["a"]).status_code == 422
