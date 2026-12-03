from tests.conftest import bearer


def test_platform_admin_uses_verified_claim_and_audits_access(client, fake_db, make_business):
    make_business()
    path = "/api/v1/admin/access"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=bearer("alice")).status_code == 403
    assert client.get(path, headers=bearer("fake")).status_code == 403
    assert client.get(path, headers={"Authorization": "Bearer revoked"}).status_code == 401
    assert client.post("/api/v1/users/me", json={"platform_role": "system_admin"},
                       headers=bearer("alice")).status_code == 422
    response = client.get(path, headers=bearer("root"))
    assert response.json() == {"authorized": True}
    assert response.headers["cache-control"] == "private, no-store"
    audit = [data for key, data in fake_db.docs.items() if key.startswith("admin_audit_logs/")]
    assert len(audit) == 1
    assert audit[0]["actor_uid"] == "root-uid"
    assert audit[0]["route"].endswith("/admin/access")

def test_overview_uses_actual_counts_and_date_rollups(client, fake_db, make_business):
    from datetime import UTC, datetime, timedelta
    from app.services.observability import context, store

    business = make_business()
    today = datetime.now(UTC).date()
    for day, latency in [(today, 35), (today - timedelta(days=1), 210)]:
        trace = context.Trace("agent_chat")
        trace.identity["business_id"] = business["id"]
        trace.occurred_at = datetime.combine(day, datetime.min.time(), UTC)
        store.persist(fake_db, trace, latency, 120)
    response = client.get("/api/v1/admin/overview", headers=bearer("root"),
                          params={"start": today.isoformat(), "end": today.isoformat()})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["totals"]["requests"] == 1
    assert data["totals"]["average_latency_ms"] == 35
    assert data["totals"]["p95_latency_ms"] == 50
    assert data["business_counts"]["businesses"] == 1
    assert len(data["daily"]) == 1
    assert data["by_business"][0]["name"] == business["name"]
    assert data["totals"]["estimated_cost_usd"] is None
    assert client.get("/api/v1/admin/overview", headers=bearer("root"),
                      params={"start": "2000-01-01"}).status_code == 400

def test_business_reports_are_scoped_and_inventory_is_searchable(client, fake_db, make_business):
    from app.services.observability import context, store

    alpha = make_business(name="Alpha Cafe")
    beta = make_business(user="bob", name="Beta Clinic", business_type="clinic")
    for business, requests in [(alpha, 2), (beta, 3)]:
        for _ in range(requests):
            trace = context.Trace("agent_chat")
            trace.identity.update(business_id=business["id"], conversation_id="chat")
            store.persist(fake_db, trace, 9, 120)

    headers = bearer("root")
    endpoint = "/api/v1/admin/businesses"
    result = client.get(endpoint, headers=headers, params={"sort": "requests", "limit": 1}).json()
    assert result["total"] == 2 and result["items"][0]["id"] == beta["id"]
    result = client.get(endpoint, headers=headers, params={"sort": "requests", "limit": 1, "page": 2}).json()
    assert result["items"][0]["id"] == alpha["id"]
    result = client.get(endpoint, headers=headers, params={"search": "ALPHA"}).json()
    assert result["total"] == 1
    detail = client.get(f"{endpoint}/{alpha['id']}", headers=headers).json()
    assert detail["members"]["items"][0]["uid"] == "alice-uid"
    analytics = f"{endpoint}/{alpha['id']}/analytics"
    result = client.get(analytics, headers=headers).json()
    assert result["totals"]["requests"] == 2
    assert result["observed_conversations"] == 1
    assert client.get(analytics, headers=bearer("alice")).status_code == 403
    assert client.get(analytics, headers=bearer("bob")).status_code == 403
    assert client.get(f"{endpoint}/missing/analytics", headers=headers).status_code == 404

def test_request_cursor_pagination_and_business_scope(client, fake_db, make_business):
    from app.services.observability import context, store

    first = make_business(name="First")
    second = make_business(user="bob", name="Second")
    traces = {}
    for business in [first, first, second]:
        trace = context.Trace("agent_chat")
        trace.identity["business_id"] = business["id"]
        traces.setdefault(business["id"], []).append(trace.id)
        store.persist(fake_db, trace, 20, 120)
    path = "/api/v1/admin/requests"
    headers = bearer("root")
    options = {"business_id": first["id"], "limit": 1}
    data = client.get(path, params=options, headers=headers).json()
    assert len(data["items"]) == 1 and data["next_cursor"]
    next_data = client.get(path, params={**options, "cursor": data["next_cursor"]}, headers=headers).json()
    assert next_data["next_cursor"] is None
    assert {data["items"][0]["request_id"], next_data["items"][0]["request_id"]} == set(traces[first["id"]])
    other = traces[second["id"]][0]
    assert client.get(path, headers=headers, params={**options, "cursor": other}).status_code == 400
    assert client.get(f"{path}/{other}", headers=headers, params={"business_id": first["id"]}).status_code == 404
    detail = client.get(f"{path}/{other}", headers=headers).json()
    assert detail["stages"][0]["name"] == "request_received"
    assert client.get(f"{path}/{other}", headers=bearer("alice")).status_code == 403

def test_rag_and_agent_reports_and_optional_feedback_are_tenant_scoped(client, fake_db, make_business):
    from types import SimpleNamespace
    from app.services.observability import context, feedback, store
    from tests.test_agents import create_agent

    alpha = make_business(name="Alpha")
    beta = make_business(user="bob", name="Beta")
    agent = create_agent(client, alpha["id"]).json()
    traces = []
    for business, score in [(alpha, 0.92), (beta, 0.37)]:
        trace = context.Trace("agent_chat")
        trace.identity.update(business_id=business["id"], agent_id=agent["agent_id"])
        sample = SimpleNamespace(chunk_id="chunk", document_id="same-doc", knowledge_entry_id=None, score=score)
        handle = context.current.set(trace)
        try:
            context.retrieval(model="text-embedding-3-small", top_k=5, embedding_ms=3, vector_ms=4,
                              sources=[sample], filter_ok=True, complete=True)
        finally:
            context.current.reset(handle)
        store.persist(fake_db, trace, 25, 120)
        traces.append(trace)
    assert traces[0].id != traces[1].id
    feedback.record_feedback(fake_db, traces[0].id, alpha["id"], "voter-one", "up")
    feedback.record_feedback(fake_db, traces[0].id, alpha["id"], "voter-one", "down")
    feedback.record_evaluation(fake_db, traces[0].id, alpha["id"], "dataset-v1", {"recall_at_k": .8})
    params = {"business_id": alpha["id"]}
    headers = bearer("root")
    result = client.get("/api/v1/admin/rag/overview", params=params, headers=headers)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["totals"]["retrievals"] == 1 and data["by_agent"][0]["retrievals"] == 1
    assert data["sources"] == [{"key": "document:same-doc", "business_id": alpha["id"], "hits": 1}]
    assert data["feedback"] == {"up": 0, "down": 1}
    assert data["evaluation"] == {"recall_at_k": .8}
    assert client.get("/api/v1/admin/agents", params=params, headers=headers).json()["total"] == 1
    assert client.get(f"/api/v1/admin/agents/{agent['agent_id']}/analytics", params=params,
                      headers=headers).json()["totals"]["requests"] == 1
    assert client.get(f"/api/v1/admin/agents/{agent['agent_id']}/analytics",
                      params={"business_id": beta["id"]}, headers=headers).status_code == 404
    groups = client.get("/api/v1/admin/usage/by-agent", params=params, headers=headers)
    assert groups.status_code == 200 and groups.json()["items"][0]["name"] == agent["name"]

def test_alert_configuration_grouped_errors_and_settings_are_admin_only(client, fake_db, make_business):
    from app.services.observability import context, store

    business = make_business()
    for _ in range(2):
        trace = context.Trace("agent_chat")
        trace.identity.update(business_id=business["id"], agent_id="agent-1")
        trace.report_error("openai", "chat_completion", terminal=True)
        store.persist(fake_db, trace, 300, 120)
    path = "/api/v1/admin/settings/alerts"
    assert client.put(path, headers=bearer("alice"), json={"requests": 1}).status_code == 403
    headers = bearer("root")
    assert client.put(path, headers=headers, json={"requests": 0}).status_code == 422
    assert client.put(path, headers=headers, json={"role": "system_admin"}).status_code == 422
    assert client.put(path, headers=headers, json={"requests": 1, "error_rate": .5, "latency_ms": 150}).status_code == 200
    params = {"business_id": business["id"]}
    alerts = client.get("/api/v1/admin/alerts", headers=headers, params=params).json()
    assert {row["metric"] for row in alerts["alerts"]} == {"requests", "error_rate", "latency_ms"}
    errors = client.get("/api/v1/admin/errors", headers=headers, params=params).json()
    assert errors["groups"][0]["count"] == 2 and errors["groups"][0]["category"] == "openai"
    assert errors["by_agent"][0]["agent_id"] == "agent-1"
    assert client.get("/api/v1/admin/performance", headers=headers, params=params).json()["totals"]["error_rate"] == 1
    settings = client.get("/api/v1/admin/settings", headers=headers).json()
    assert settings["reporting_timezone"] == "UTC" and settings["retention_days"] == 120
    assert "openai_api_key" not in settings and "firebase_credentials_path" not in settings

def test_every_platform_endpoint_inherits_admin_authorization(client):
    import re

    paths = client.app.openapi()["paths"]
    operations = [(method, path) for path, methods in paths.items() if path.startswith("/api/v1/admin/")
                  for method in methods if method in ("get", "put")]
    assert len(operations) >= 20
    for method, template in operations:
        path = re.sub(r"\{(\w+)\}", lambda match: {
            "request_id": "a" * 32, "scope": "model",
        }.get(match[1], "fixture"), template)
        assert client.request(method, path).status_code == 401, path
        assert client.request(method, path, headers=bearer("alice")).status_code == 403, path
