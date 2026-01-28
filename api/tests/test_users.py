"""Unit tests for user endpoints."""

import pytest


class TestUserEndpoints:
    """Test cases for /users endpoints."""

    def test_create_user_success(self, client, sample_user_data):
        """Test successful user creation."""
        response = client.post("/users", json=sample_user_data)

        assert response.status_code == 201
        data = response.json()
        assert data["email"] == sample_user_data["email"]
        assert "user_id" in data
        assert "password_hash" not in data  # Should not expose password

    def test_create_user_duplicate_email(self, client, sample_user_data):
        """Test duplicate email returns 409."""
        # Create first user
        client.post("/users", json=sample_user_data)

        # Try to create with same email
        response = client.post("/users", json=sample_user_data)

        assert response.status_code == 409
        assert "already registered" in response.json()["detail"]

    def test_create_user_invalid_email(self, client):
        """Test invalid email format returns 422."""
        response = client.post(
            "/users", json={"email": "not-an-email", "password": "password123"}
        )

        assert response.status_code == 422

    def test_create_user_short_password(self, client):
        """Test password too short returns 422."""
        response = client.post(
            "/users", json={"email": "test@example.com", "password": "short"}
        )

        assert response.status_code == 422

    def test_get_user_by_id(self, client, sample_user_data):
        """Test getting user by ID."""
        # Create user
        create_response = client.post("/users", json=sample_user_data)
        user_id = create_response.json()["user_id"]

        # Get user
        response = client.get(f"/users/{user_id}")

        assert response.status_code == 200
        assert response.json()["email"] == sample_user_data["email"]

    def test_get_user_by_email(self, client, sample_user_data):
        """Test getting user by email."""
        # Create user
        client.post("/users", json=sample_user_data)

        # Get user by email
        response = client.get(f"/users/{sample_user_data['email']}")

        assert response.status_code == 200
        assert response.json()["email"] == sample_user_data["email"]

    def test_get_user_not_found(self, client):
        """Test getting non-existent user returns 404."""
        response = client.get("/users/99999")

        assert response.status_code == 404
