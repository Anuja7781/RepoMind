from sqlalchemy import ForeignKey, Float
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.models import Base


class Prediction(Base):
    __tablename__ = "predictions"

    prediction_id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.session_id"))
    health_score: Mapped[float] = mapped_column(Float)
