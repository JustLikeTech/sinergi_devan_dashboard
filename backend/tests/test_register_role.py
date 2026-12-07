import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
import main


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[database.get_db] = override_get_db
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_register_ignores_role_admin(client):
    r = client.post("/api/auth/register", json={
        "username": "budi", "email": "budi@example.com", "password": "Rahasia#123",
        "full_name": "Budi", "role": "admin"})
    assert r.status_code == 201 and r.json()["role"] == "user"
