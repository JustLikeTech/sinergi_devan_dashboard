def test_register_ignores_role_admin(client):
    r = client.post("/api/auth/register", json={
        "username": "budi", "email": "budi@example.com", "password": "Rahasia#123",
        "full_name": "Budi", "role": "admin"})
    assert r.status_code == 201 and r.json()["role"] == "user"
