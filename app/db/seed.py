from app.core.security import hash_password
from app.db.session import write
from app.models import Brand, User
from app.repositories import user as user_repository

# Brand, username, password
DEMO_USERS = [
    ("Pinecrate", "pinecrate", "pinecrate-demo"),
    ("Lowtide", "lowtide", "lowtide-demo"),
]


def create_demo_users() -> None:
    """The two brands of the assignment, made once."""
    with write() as db:
        if user_repository.has_users(db):
            return
        for brand_name, username, password in DEMO_USERS:
            brand = Brand(name=brand_name)
            user = User(username=username, password_hash=hash_password(password), brand=brand)
            db.add(user)
            db.flush()  # saved one at a time, so Pinecrate is always brand 1
