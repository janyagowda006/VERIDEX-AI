import tempfile
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.models.business_data import Base
from app.services.data_ingestion import ingest_csv_to_db
from app.api.deps import seed_default_users_if_needed
from scripts.generate_data import generate_synthetic_data


@pytest.fixture(scope="module")
def test_db_session():
    """
    Shared pytest fixture creating an in-memory SQLite database populated with synthetic dataset.
    Uses StaticPool so in-memory tables persist across threads during FastAPI TestClient tests.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()

    seed_default_users_if_needed(session)

    with tempfile.TemporaryDirectory() as tmp_dir:
        generate_synthetic_data(seed=42, output_dir=tmp_dir)
        ingest_csv_to_db(tmp_dir, session)

    yield session
    session.close()


@pytest.fixture
def a1_headers():
    """Real signed Bearer tokens for explicit roles in isolated test DBs."""
    from app.core.auth import create_access_token
    from app.models.user import User

    def issue(db, role="ANALYST"):
        user_id = f"usr_{role.lower()}_01"
        user = db.query(User).filter_by(user_id=user_id).one_or_none()
        if user is None:
            assert seed_default_users_if_needed(
                db, environment="development", allow_test_seed=True
            ) is True
            user = db.query(User).filter_by(user_id=user_id).one()
        assert user.is_active and user.role == role
        token = create_access_token(
            {"user_id": user.user_id, "email": user.email, "role": user.role},
            environment="development"
        )
        return {"Authorization": f"Bearer {token}"}

    return issue


@pytest.fixture
def a1_verifier_client(test_db_session, a1_headers):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.core.db import get_db

    test_app = create_app(environment="development")
    test_app.dependency_overrides[get_db] = lambda: test_db_session
    with TestClient(
        test_app, headers=a1_headers(test_db_session)
    ) as client:
        yield client
