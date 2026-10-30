from datetime import date, datetime
from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Station(Base):
    __tablename__ = "stations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255),nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255))
    operator: Mapped[str | None] = mapped_column(String(255))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    elevation_m: Mapped[float | None] = mapped_column(Float)
    timezone: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="active")
    observations: Mapped[list["Observation"]] = relationship(back_populates="station")
    sources: Mapped[list["Source"]] = relationship(back_populates="station")


class Variable(Base):
    __tablename__ = "variables"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    synoptic_code: Mapped[str | None] = mapped_column(String(100))
    aggregation: Mapped[str | None] = mapped_column(String(20))
    observations: Mapped[list["Observation"]] = relationship(back_populates="variable")
    sources: Mapped[list["Source"]] = relationship(back_populates="variable")


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("station_id", "variable_id", "source"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    variable_id: Mapped[int] = mapped_column(ForeignKey("variables.id"), nullable=False)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    source_station_code: Mapped[str | None] = mapped_column(String(255))
    source_variable_code: Mapped[str | None] = mapped_column(String(255))
    api_endpoint: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    station: Mapped["Station"] = relationship(back_populates="sources")
    variable: Mapped["Variable"] = relationship(back_populates="sources")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    uploads: Mapped[list["Upload"]] = relationship(back_populates="user")
    api_keys: Mapped[list["ApiKey"]] = relationship(back_populates="user")


class Upload(Base):
    __tablename__ = "uploads"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_checksum: Mapped[str | None] = mapped_column(String(128))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    accepted_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    user: Mapped["User"] = relationship(back_populates="uploads")
    observations: Mapped[list["Observation"]] = relationship(back_populates="upload")


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(100), nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="read")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped["User"] = relationship(back_populates="api_keys")


class Observation(Base):
    __tablename__ = "observations"
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), primary_key=True)
    variable_id: Mapped[int] = mapped_column(ForeignKey("variables.id"), primary_key=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, primary_key=True, default=0)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    local_date: Mapped[date | None] = mapped_column(Date)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    quality_flag: Mapped[str] = mapped_column(String(50), nullable=False, default="unreviewed")
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    station: Mapped["Station"] = relationship(back_populates="observations")
    variable: Mapped["Variable"] = relationship(back_populates="observations")
    upload: Mapped["Upload | None"] = relationship(back_populates="observations")