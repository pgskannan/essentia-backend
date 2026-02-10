from sqlalchemy import (create_engine, Column, String, Integer, DateTime, Enum, Text, ForeignKey, JSON, BigInteger)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
import enum
import datetime
import os

DATABASE_URL = os.environ.get('ESSENTIA_DB_URL', 'sqlite:///./essentia.db')
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith('sqlite') else {})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

class JobStatus(str, enum.Enum):
    PENDING = 'PENDING'
    RUNNING = 'RUNNING'
    SUCCESS = 'SUCCESS'
    FAILED = 'FAILED'

class Job(Base):
    __tablename__ = 'jobs'
    id = Column(String, primary_key=True)
    book_id = Column(String, index=True)
    user_id = Column(String, nullable=True)
    status = Column(Enum(JobStatus), default=JobStatus.PENDING)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

class JobStage(Base):
    __tablename__ = 'job_stages'
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, ForeignKey('jobs.id'))
    stage_name = Column(String, index=True)
    status = Column(Enum(JobStatus), default=JobStatus.PENDING)
    retry_count = Column(Integer, default=0)
    last_error = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

class Artifact(Base):
    __tablename__ = 'artifacts'
    id = Column(String, primary_key=True)
    job_id = Column(String, ForeignKey('jobs.id'), index=True)
    stage_name = Column(String, index=True)
    artifact_type = Column(String, index=True)
    storage_backend = Column(String)
    storage_uri = Column(String)
    content_hash = Column(String, index=True)
    size_bytes = Column(BigInteger)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


def init_db():
    Base.metadata.create_all(bind=engine)

# Initialize DB at import time for dev convenience
init_db()
