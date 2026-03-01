"""Unit tests for auth endpoints (replaces deleted /users tests)."""

import pytest


class TestAuthEndpoints:
    """Test cases for /auth endpoints."""

    def test_register_success(self, client, sample_user_data):
        """Test successful user registration."""
        response = client.post("/auth/register", json=sample_user_data)

        assert response.status_code == 201
        data = response.json()
        assert data["email"] == sample_user_data["email"]
        assert "user_id" in data
        assert "password_hash" not in data  # should not expose password hash

    def test_register_duplicate_email(self, client, sample_user_data):
        """Test duplicate email returns 409."""
        # Register first time
        client.post("/auth/register", json=sample_user_data)

        # Register again with same email
        response = client.post("/auth/register", json=sample_user_data)

        assert response.status_code == 409
        assert "already registered" in response.json()["detail"].lower()

    def test_register_invalid_email(self, client):
        """Test invalid email format returns 422."""
        response = client.post(
            "/auth/register",
            json={"email": "not-an-email", "password": "password123"},
        )
        assert response.status_code == 422

    def test_register_short_password(self, client):
        """Test password too short returns 422 (if enforced by schema)."""
        response = client.post(
            "/auth/register",
            json={"email": "test@example.com", "password": "short"},
        )
        assert response.status_code == 422

    def test_login_success_returns_tokens(self, client, sample_user_data):
        """Test login returns access and refresh tokens."""
        client.post("/auth/register", json=sample_user_data)

        response = client.post("/auth/login", json=sample_user_data)
        assert response.status_code == 200

        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert isinstance(data["access_token"], str) and data["access_token"]
        assert isinstance(data["refresh_token"], str) and data["refresh_token"]

    def test_login_wrong_password(self, client, sample_user_data):
        """Test incorrect password returns 401."""
        client.post("/auth/register", json=sample_user_data)

        response = client.post(
            "/auth/login",
            json={"email": sample_user_data["email"], "password": "wrongpassword"},
        )
        assert response.status_code == 401
        assert "incorrect" in response.json()["detail"].lower()

    def test_me_requires_auth(self, client):
        """Test /auth/me requires bearer token."""
        response = client.get("/auth/me")
        assert response.status_code == 401

    def test_me_success_with_token(self, client, sample_user_data):
        """Test /auth/me returns current user when authorized."""
        client.post("/auth/register", json=sample_user_data)

        login_res = client.post("/auth/login", json=sample_user_data)
        access_token = login_res.json()["access_token"]

        me_res = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )

        assert me_res.status_code == 200
        data = me_res.json()
        assert data["email"] == sample_user_data["email"]
        assert "password_hash" not in data
        assert "user_id" in data