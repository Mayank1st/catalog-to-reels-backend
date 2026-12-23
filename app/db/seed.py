from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import write
from app.models import Brand, User

DEMO_USERS = [("Pinecrate", "pinecrate", "pinecrate-demo"), ("Lowtide", "lowtide", "lowtide-demo")]


def demo_users() -> None:
    """The two brands of the assignment, once."""
    with write() as db:
        if db.scalar(select(User.id).limit(1)):
            return
        for brand, username, password in DEMO_USERS:
            db.add(User(username=username, password_hash=hash_password(password), brand=Brand(name=brand)))
            db.flush()  # one at a time, so Pinecrate is brand 1
