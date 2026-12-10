"""Admin account bootstrap and admin-only plan settings."""
import pytest

from tests.conftest import signup

ADMIN_EMAIL = "admin@example.com"
ADMIN_PW = "Adm1n!Test-Pass"


async def _bootstrap(monkeypatch, password=ADMIN_PW):
    from app import settings
    from app.bootstrap import ensure_admin

    monkeypatch.setenv("ADMIN_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    settings.get_settings.cache_clear()
    return await ensure_admin()


async def _login_admin(client, password=ADMIN_PW):
    resp = await client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_bootstrap_creates_then_keeps_admin(client, monkeypatch):
    assert await _bootstrap(monkeypatch) == "created"
    assert await _bootstrap(monkeypatch) == "unchanged"
    me = await _login_admin(client)
    assert me["is_admin"] is True and me["email_verified"] is True


async def test_bootstrap_password_change_and_promotion(client, monkeypatch):
    await signup(client, ADMIN_EMAIL)  # an ordinary account that already uses the email
    await client.post("/api/auth/logout")
    assert await _bootstrap(monkeypatch) == "updated"
    await _login_admin(client)
    assert await _bootstrap(monkeypatch, "N3w!Admin-Pass") == "updated"
    assert (await client.get("/api/auth/me")).status_code == 401  # old sessions are signed out
    await _login_admin(client, "N3w!Admin-Pass")


async def test_bootstrap_rejects_weak_password(env, monkeypatch):
    with pytest.raises(SystemExit):
        await _bootstrap(monkeypatch, "weak")


async def test_bootstrap_not_configured(env):
    from app.bootstrap import ensure_admin

    assert await ensure_admin() is None


async def test_normal_user_cannot_use_admin(client):
    await signup(client, "user@example.com")
    assert (await client.get("/api/admin/pricing")).status_code == 403
    assert (await client.put("/api/admin/pricing", json={"pro_price_label": "1 USD"})).status_code == 403
    assert (await client.get("/api/admin/stats")).status_code == 403
    me = (await client.get("/api/auth/me")).json()
    assert me["is_admin"] is False


async def test_anonymous_cannot_use_admin(client):
    assert (await client.get("/api/admin/pricing")).status_code == 401


async def test_admin_sets_prices_and_limits(client, monkeypatch):
    await _bootstrap(monkeypatch)
    await _login_admin(client)
    resp = await client.put("/api/admin/pricing", json={
        "pro_price_label": "12 USD / month", "pro_monthly_minutes": 600,
        "free_max_active_jobs": 1, "stripe_payment_link": "https://buy.stripe.com/new_link"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["values"]["pro_price_label"] == "12 USD / month"
    assert set(body["overridden"]) == {"pro_price_label", "pro_monthly_minutes", "free_max_active_jobs",
                                       "stripe_payment_link"}

    config = (await client.get("/api/config")).json()
    assert config["pro_price_label"] == "12 USD / month"
    assert config["pro_monthly_minutes"] == 600 and config["free_max_active_jobs"] == 1

    # Every user sees the new link and limits.
    await client.post("/api/auth/logout")
    await signup(client, "buyer@example.com")
    url = (await client.post("/api/billing/checkout")).json()["url"]
    assert url.startswith("https://buy.stripe.com/new_link?")
    assert (await client.get("/api/auth/me")).json()["max_active_jobs"] == 1

    # null resets to the environment default.
    await client.post("/api/auth/logout")
    await _login_admin(client)
    body = (await client.put("/api/admin/pricing", json={"pro_price_label": None})).json()
    assert body["values"]["pro_price_label"] == body["defaults"]["pro_price_label"]
    assert "pro_price_label" not in body["overridden"]


@pytest.mark.parametrize("payload", [
    {"stripe_payment_link": "https://evil.example.com/pay"},
    {"stripe_payment_link": "http://buy.stripe.com/x"},
    {"pro_monthly_minutes": -5},
    {"free_max_active_jobs": 0},
    {"pro_price_label": ""},
    {},
])
async def test_admin_input_is_validated(client, monkeypatch, payload):
    await _bootstrap(monkeypatch)
    await _login_admin(client)
    assert (await client.put("/api/admin/pricing", json=payload)).status_code in (400, 422)


async def test_admin_can_turn_payments_off_and_see_stats(client, monkeypatch):
    await _bootstrap(monkeypatch)
    await _login_admin(client)
    assert (await client.put("/api/admin/pricing", json={"stripe_payment_link": ""})).status_code == 200
    assert (await client.get("/api/config")).json()["billing_enabled"] is False
    stats = (await client.get("/api/admin/stats")).json()
    assert stats["users"] == 1 and stats["pro_users"] == 0
