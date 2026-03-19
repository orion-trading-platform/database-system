"""Auth endpoint tests against CustomAuthService (in-memory SQLite + InMemoryTokenStore)."""

import pytest
import uuid
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

USER_EMAIL = "alice@example.com"
USER_PASSWORD = "strongpass123"


def _register(client: TestClient, email=USER_EMAIL, password=USER_PASSWORD):
    random_ip = str(uuid.uuid4())
    return client.post("/auth/register", json={"email": email, "password": password}, headers={"X-Forwarded-For": random_ip})

def _login(client: TestClient, email=USER_EMAIL, password=USER_PASSWORD):
    random_ip = str(uuid.uuid4())
    return client.post("/auth/login", json={"email": email, "password": password}, headers={"X-Forwarded-For": random_ip})


def _auth_header(access_token: str) -> dict:
    return {"Authorization": f"Bearer {access_token}"}


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class TestRegister:
    def test_register_success(self, client):
        resp = _register(client)
        assert resp.status_code == 201
        data = resp.json()
        assert data["email"] == USER_EMAIL
        assert "user_id" in data
        assert "password_hash" not in data

    def test_register_duplicate_email(self, client):
        _register(client)
        resp = _register(client)
        assert resp.status_code == 409
        assert "already registered" in resp.json()["detail"].lower()

    def test_register_password_too_short(self, client):
        resp = _register(client, password="short")
        assert resp.status_code == 422  # Pydantic validation

    def test_register_invalid_email(self, client):
        resp = _register(client, email="not-an-email")
        assert resp.status_code == 422

    def test_register_case_insensitive_email(self, client):
        _register(client, email="Alice@Example.COM")
        resp = _register(client, email="alice@example.com")
        assert resp.status_code == 409


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


class TestLogin:
    def test_login_success(self, client):
        _register(client)
        resp = _login(client)
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert isinstance(data["access_token"], str) and data["access_token"]
        assert isinstance(data["refresh_token"], str) and data["refresh_token"]

    def test_login_wrong_password(self, client):
        _register(client)
        resp = _login(client, password="wrongpassword1")
        assert resp.status_code == 401
        assert "incorrect" in resp.json()["detail"].lower()

    def test_login_nonexistent_user(self, client):
        resp = _login(client)
        assert resp.status_code == 401

    def test_login_case_insensitive_email(self, client):
        _register(client, email="alice@example.com")
        resp = _login(client, email="Alice@Example.COM")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# /auth/me
# ---------------------------------------------------------------------------


class TestMe:
    def test_me_success(self, client):
        _register(client)
        tokens = _login(client).json()
        resp = client.get("/auth/me", headers=_auth_header(tokens["access_token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data["email"] == USER_EMAIL
        assert "password_hash" not in data
        assert "user_id" in data

    def test_me_no_token(self, client):
        resp = client.get("/auth/me")
        assert resp.status_code in (401, 403)

    def test_me_invalid_token(self, client):
        resp = client.get("/auth/me", headers=_auth_header("garbage.token.here"))
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Token refresh
# ---------------------------------------------------------------------------


class TestRefresh:
    def test_refresh_success(self, client):
        _register(client)
        tokens = _login(client).json()
        resp = client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert resp.status_code == 200
        new_tokens = resp.json()
        assert "access_token" in new_tokens
        assert "refresh_token" in new_tokens
        # New tokens should differ from old ones
        assert new_tokens["access_token"] != tokens["access_token"]
        assert new_tokens["refresh_token"] != tokens["refresh_token"]

    def test_refresh_old_token_revoked(self, client):
        """After rotation, the old refresh token must be rejected."""
        _register(client)
        tokens = _login(client).json()
        old_refresh = tokens["refresh_token"]

        # Use it once (success)
        client.post("/auth/refresh", json={"refresh_token": old_refresh})

        # Use it again (should fail — already rotated)
        resp = client.post("/auth/refresh", json={"refresh_token": old_refresh})
        assert resp.status_code == 401

    def test_refresh_invalid_token(self, client):
        resp = client.post("/auth/refresh", json={"refresh_token": "bad.token"})
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


class TestLogout:
    def test_logout_revokes_refresh(self, client):
        _register(client)
        tokens = _login(client).json()
        resp = client.post(
            "/auth/logout", json={"refresh_token": tokens["refresh_token"]}
        )
        assert resp.status_code == 204

        # Refresh with the revoked token should fail
        resp = client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Change password
# ---------------------------------------------------------------------------


class TestChangePassword:
    def test_change_password_success(self, client):
        _register(client)
        tokens = _login(client).json()
        resp = client.post(
            "/auth/change-password",
            json={"current_password": USER_PASSWORD, "new_password": "newpass12345"},
            headers=_auth_header(tokens["access_token"]),
        )
        assert resp.status_code == 204

        # Old password should no longer work
        resp = _login(client, password=USER_PASSWORD)
        assert resp.status_code == 401

        # New password works
        resp = _login(client, password="newpass12345")
        assert resp.status_code == 200

    def test_change_password_wrong_current(self, client):
        _register(client)
        tokens = _login(client).json()
        resp = client.post(
            "/auth/change-password",
            json={"current_password": "wrongcurrent1", "new_password": "newpass12345"},
            headers=_auth_header(tokens["access_token"]),
        )
        assert resp.status_code == 401

    def test_change_password_no_auth(self, client):
        resp = client.post(
            "/auth/change-password",
            json={"current_password": USER_PASSWORD, "new_password": "newpass12345"},
        )
        assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Forgot / Reset password
# ---------------------------------------------------------------------------


class TestForgotResetPassword:
    def test_forgot_password_existing_user(self, client):
        _register(client)
        resp = client.post("/auth/forgot-password", json={"email": USER_EMAIL})
        assert resp.status_code == 202

    def test_forgot_password_unknown_email(self, client):
        """Must still return 202 (no user enumeration)."""
        resp = client.post(
            "/auth/forgot-password", json={"email": "nobody@example.com"}
        )
        assert resp.status_code == 202

    def test_reset_password_invalid_token(self, client):
        resp = client.post(
            "/auth/reset-password",
            json={"token": "bogus-token", "new_password": "newpass12345"},
        )
        assert resp.status_code == 400

    def test_reset_password_full_flow(self, client, token_store):
        """Register -> forgot -> verify token stored -> confirm bad token rejected."""
        _register(client)
        client.post("/auth/forgot-password", json={"email": USER_EMAIL})

        # Verify the store recorded exactly one password-reset token
        pr_keys = [k for k in token_store._data if k.startswith("pr:")]
        assert len(pr_keys) == 1, "Expected exactly one password-reset token in store"

        # A bogus token is still rejected
        resp = client.post(
            "/auth/reset-password",
            json={"token": "wrong-token", "new_password": "newpass12345"},
        )
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# OAuth2 /auth/token endpoint (for Swagger UI compatibility)
# ---------------------------------------------------------------------------


class TestOAuth2Token:
    def test_token_endpoint(self, client):
        _register(client)
        resp = client.post(
            "/auth/token",
            data={"username": USER_EMAIL, "password": USER_PASSWORD},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    def test_token_endpoint_wrong_password(self, client):
        _register(client)
        resp = client.post(
            "/auth/token",
            data={"username": USER_EMAIL, "password": "wrongpass123"},
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Integration: full user lifecycle
# ---------------------------------------------------------------------------


class TestAuthLifecycle:
    def test_register_login_me_refresh_logout(self, client):
        """Full happy-path lifecycle."""
        # 1. Register
        reg = _register(client)
        assert reg.status_code == 201

        # 2. Login
        tokens = _login(client).json()
        access = tokens["access_token"]
        refresh = tokens["refresh_token"]

        # 3. /me
        me = client.get("/auth/me", headers=_auth_header(access))
        assert me.status_code == 200
        assert me.json()["email"] == USER_EMAIL

        # 4. Refresh
        new_tokens = client.post(
            "/auth/refresh", json={"refresh_token": refresh}
        ).json()
        new_access = new_tokens["access_token"]
        new_refresh = new_tokens["refresh_token"]

        # Old refresh is revoked
        assert (
            client.post("/auth/refresh", json={"refresh_token": refresh}).status_code
            == 401
        )

        # New access works
        assert (
            client.get("/auth/me", headers=_auth_header(new_access)).status_code == 200
        )

        # 5. Logout
        assert (
            client.post(
                "/auth/logout", json={"refresh_token": new_refresh}
            ).status_code
            == 204
        )

        # Refresh after logout fails
        assert (
            client.post(
                "/auth/refresh", json={"refresh_token": new_refresh}
            ).status_code
            == 401
        )



# ---------------------------------------------------------------------------
# Rate Limiting
# ---------------------------------------------------------------------------

class TestRateLimiting:
    def test_login_rate_limit(self, client):
        # Use a unique IP so we don't pollute the rate limits of other tests
        headers = {"X-Forwarded-For": "192.168.1.100"}
        
        # First 10 requests should process normally (might be 401s due to bad creds, but not 429)
        for _ in range(10):
            resp = client.post("/auth/login", json={"email": "a@b.com", "password": "x"}, headers=headers)
            assert resp.status_code != 429
            
        # 11th request must hit the rate limit
        resp = client.post("/auth/login", json={"email": "a@b.com", "password": "x"}, headers=headers)
        assert resp.status_code == 429
        assert "Retry-After" in resp.headers

    def test_register_rate_limit(self, client):
        headers = {"X-Forwarded-For": "192.168.1.101"}
        
        for _ in range(5):
            resp = client.post("/auth/register", json={"email": "a@b.com", "password": "strongpass123"}, headers=headers)
            assert resp.status_code != 429

        resp = client.post("/auth/register", json={"email": "a@b.com", "password": "strongpass123"}, headers=headers)
        assert resp.status_code == 429
        assert "Retry-After" in resp.headers

    def test_forgot_password_rate_limit(self, client):
        headers = {"X-Forwarded-For": "192.168.1.102"}
        
        for _ in range(3):
            resp = client.post("/auth/forgot-password", json={"email": USER_EMAIL}, headers=headers)
            assert resp.status_code != 429

        resp = client.post("/auth/forgot-password", json={"email": USER_EMAIL}, headers=headers)
        assert resp.status_code == 429
        assert "Retry-After" in resp.headers
