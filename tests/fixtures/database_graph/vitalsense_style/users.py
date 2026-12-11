from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.models.models import Base as ORMBase


class UserRecord(ORMBase):
    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    sessions: Mapped[list["SessionRecord"]] = relationship(
        "SessionRecord", back_populates="user"
    )
