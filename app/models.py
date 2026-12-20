from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Enum as SQLEnum, JSON, DateTime, Float, Text
from sqlalchemy.orm import relationship
import datetime
from enum import Enum
from .database import Base
from .config.taxonomy import PaperEnum, ConfidenceEnum

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    verified = Column(Boolean, default=False)
    auth_version = Column(Integer, nullable=False, default=0)

    test_sessions = relationship("TestSession", back_populates="user")

class ScheduledTest(Base):
    __tablename__ = "scheduled_tests"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    due_at = Column(DateTime, nullable=False)
    exam_at = Column(DateTime, nullable=True)
    paper = Column(SQLEnum(PaperEnum), nullable=False)
    question_ids = Column(JSON, nullable=False)
    confirmed = Column(Boolean, default=False)
    session_id = Column(Integer, ForeignKey("test_sessions.id"), nullable=True)


class LoginOTP(Base):
    __tablename__ = "login_otps"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    token_hash = Column(String, nullable=False, index=True)
    code_hash = Column(String, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    last_sent_at = Column(DateTime, nullable=False)
    window_start = Column(DateTime, nullable=False)
    send_count = Column(Integer, nullable=False, default=0)
    attempts = Column(Integer, nullable=False, default=0)
    consumed = Column(Boolean, nullable=False, default=False)
    purpose = Column(String, nullable=False, default="registration")


class Question(Base):
    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, index=True)
    year = Column(Integer, index=True)
    paper = Column(SQLEnum(PaperEnum), index=True)
    
    question_hi = Column(String)
    question_en = Column(String)
    
    # Store options as JSON array of 4 strings
    options_hi = Column(JSON)
    options_en = Column(JSON)
    
    subject = Column(String, index=True)
    topic = Column(String, index=True)
    
    # Answer verification fields
    answer = Column(String, nullable=True) # A, B, C, or D
    confidence = Column(SQLEnum(ConfidenceEnum), nullable=True)
    verified = Column(Boolean, default=False)
    explanation_en = Column(Text, nullable=True)
    explanation_hi = Column(Text, nullable=True)
    source_urls = Column(JSON, nullable=True)
    
    # Optional fields for analytics
    estimated_difficulty = Column(String, nullable=True) # Easy, Medium, Hard

class TestSessionType(str, Enum):
    TOPIC = "TOPIC"
    YEAR = "YEAR"
    MOCK = "MOCK"
    CUSTOM = "CUSTOM"

class TestSession(Base):
    __tablename__ = "test_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    session_type = Column(SQLEnum(TestSessionType))
    paper = Column(SQLEnum(PaperEnum))
    
    start_time = Column(DateTime, default=datetime.datetime.utcnow)
    end_time = Column(DateTime, nullable=True)
    
    score = Column(Float, default=0.0)
    total_questions = Column(Integer, default=0)
    time_limit_minutes = Column(Integer, nullable=True)
    time_limit_seconds = Column(Integer, nullable=True)
    second_started_at = Column(DateTime, nullable=True)
    
    user = relationship("User", back_populates="test_sessions")
    attempts = relationship("TestAttempt", back_populates="session")

class TestAttempt(Base):
    __tablename__ = "test_attempts"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("test_sessions.id"))
    question_id = Column(Integer, ForeignKey("questions.id"))
    
    user_answer = Column(String, nullable=True) # A, B, C, D or None if unattempted
    is_correct = Column(Boolean, nullable=True)
    
    session = relationship("TestSession", back_populates="attempts")
    question = relationship("Question")
