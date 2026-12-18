async def test_consent_texts_are_public(client):
    r = await client.get("/consent-texts")
    assert r.status_code == 200
    body = r.json()
    assert [p["purpose"] for p in body["purposes"]] == [
        "service_processing", "location", "model_improvement"]  # fmt: skip
    assert [p["required"] for p in body["purposes"]] == [True, False, False]
    assert body["version"] and all(p["title"] and p["text"] for p in body["purposes"])
