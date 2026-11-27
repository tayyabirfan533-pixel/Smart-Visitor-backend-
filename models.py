from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(150), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(50), default="Employee", nullable=False)  # Admin, Receptionist, Employee
    department = Column(String(100), default="General")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    hosted_visitors = relationship("Visitor", back_populates="host_employee", foreign_keys="Visitor.host_employee_id")


class Visitor(Base):
    __tablename__ = "visitors"

    id = Column(Integer, primary_key=True, index=True)
    pass_code = Column(String(64), unique=True, index=True, nullable=False)
    full_name = Column(String(150), nullable=False)
    email = Column(String(150), nullable=True)
    phone = Column(String(50), nullable=False)
    company = Column(String(150), nullable=True)
    purpose = Column(Text, nullable=False)
    host_employee_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    registered_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    status = Column(String(50), default="Pending", nullable=False)  # Pending, Approved, Rejected, Checked-In, Checked-Out
    qr_code_base64 = Column(Text, nullable=True)

    scheduled_time = Column(DateTime, default=datetime.utcnow)
    check_in_time = Column(DateTime, nullable=True)
    check_out_time = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    host_employee = relationship("User", back_populates="hosted_visitors", foreign_keys=[host_employee_id])
