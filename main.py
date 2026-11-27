import io
import json
import uuid
import base64
from datetime import datetime, timedelta
from typing import List, Optional, Dict

import qrcode
from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from sqlalchemy import or_

from database import engine, Base, get_db, SessionLocal
from models import User, Visitor
from auth import (
    get_password_hash,
    verify_password,
    create_access_token,
    get_current_user,
    require_roles,
)

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Smart Visitor & Facility Management System API",
    description="FastAPI Backend with JWT RBAC, PostgreSQL, QR Code Pass Generation, and Real-Time WebSockets.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==================== WEBSOCKET MANAGER ====================
class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, channel: str):
        await websocket.accept()
        if channel not in self.active_connections:
            self.active_connections[channel] = []
        self.active_connections[channel].append(websocket)

    def disconnect(self, websocket: WebSocket, channel: str):
        if channel in self.active_connections and websocket in self.active_connections[channel]:
            self.active_connections[channel].remove(websocket)

    async def broadcast_to_channel(self, channel: str, message: dict):
        if channel in self.active_connections:
            dead_connections = []
            for connection in self.active_connections[channel]:
                try:
                    await connection.send_json(message)
                except Exception:
                    dead_connections.append(connection)
            for dead in dead_connections:
                self.disconnect(dead, channel)

    async def broadcast_all(self, message: dict):
        for channel in list(self.active_connections.keys()):
            await self.broadcast_to_channel(channel, message)


manager = ConnectionManager()

# ==================== PYDANTIC SCHEMAS ====================
class RegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: Optional[str] = "Employee"
    department: Optional[str] = "General"

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class StaffCreateRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str
    department: Optional[str] = "General"

class StaffUpdateRequest(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    department: Optional[str] = None
    is_active: Optional[bool] = None

class VisitorRegisterRequest(BaseModel):
    full_name: str
    email: Optional[EmailStr] = None
    phone: str
    company: Optional[str] = None
    purpose: str
    host_employee_id: int
    scheduled_time: Optional[datetime] = None

class ApprovalRequest(BaseModel):
    status: str

# ==================== QR CODE HELPER ====================
def generate_visitor_qr_base64(pass_code: str, full_name: str, host_name: str) -> str:
    payload = json.dumps({
        "pass_code": pass_code,
        "visitor": full_name,
        "host": host_name,
        "issued_at": datetime.utcnow().isoformat()
    })
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{encoded}"

# ==================== STARTUP SEED DATA ====================
@app.on_event("startup")
def seed_initial_users():
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.role == "Admin").first()
        if not admin:
            users = [
                User(
                    name="System Admin",
                    email="admin@facility.com",
                    hashed_password=get_password_hash("admin123"),
                    role="Admin",
                    department="Administration",
                ),
                User(
                    name="Sara Receptionist",
                    email="reception@facility.com",
                    hashed_password=get_password_hash("reception123"),
                    role="Receptionist",
                    department="Front Desk",
                ),
                User(
                    name="Bilal Ahmed",
                    email="employee@facility.com",
                    hashed_password=get_password_hash("employee123"),
                    role="Employee",
                    department="Engineering",
                ),
            ]
            db.add_all(users)
            db.commit()
    finally:
        db.close()

# ==================== HEALTH CHECK ====================
@app.get("/")
def health_check():
    return {
        "status": "Smart Visitor & Facility Management System API is running",
        "timestamp": datetime.utcnow().isoformat()
    }

# ==================== AUTHENTICATION ====================
@app.post("/api/auth/register", status_code=201)
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    valid_roles = ["Admin", "Receptionist", "Employee"]
    assigned_role = req.role if req.role in valid_roles else "Employee"

    existing = db.query(User).filter(User.email == req.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        name=req.name,
        email=req.email,
        hashed_password=get_password_hash(req.password),
        role=assigned_role,
        department=req.department or "General",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": user.email, "role": user.role, "id": user.id})
    return {
        "message": "User registered successfully",
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "department": user.department,
        },
    }

@app.post("/api/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not user.is_active or not verify_password(req.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_access_token({"sub": user.email, "role": user.role, "id": user.id})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "department": user.department,
        },
    }

@app.get("/api/auth/me")
def get_me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "name": current_user.name,
        "email": current_user.email,
        "role": current_user.role,
        "department": current_user.department,
    }

# ==================== EMPLOYEES LIST ====================
@app.get("/api/employees")
def list_active_employees(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    employees = db.query(User).filter(User.role == "Employee", User.is_active == True).all()
    return [{"id": e.id, "name": e.name, "email": e.email, "department": e.department} for e in employees]

# ==================== VISITOR REGISTRATION & PASS GENERATION ====================
@app.post("/api/visitors", status_code=201)
async def register_visitor(
    req: VisitorRegisterRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    host = db.query(User).filter(User.id == req.host_employee_id, User.is_active == True).first()
    if not host:
        raise HTTPException(status_code=404, detail="Host employee not found or inactive")

    pass_code = f"PASS-{uuid.uuid4().hex[:8].upper()}"
    qr_data = generate_visitor_qr_base64(pass_code, req.full_name, host.name)

    visitor = Visitor(
        pass_code=pass_code,
        full_name=req.full_name,
        email=req.email,
        phone=req.phone,
        company=req.company,
        purpose=req.purpose,
        host_employee_id=host.id,
        registered_by_id=current_user.id,
        status="Pending",
        qr_code_base64=qr_data,
        scheduled_time=req.scheduled_time or datetime.utcnow(),
    )
    db.add(visitor)
    db.commit()
    db.refresh(visitor)

    event_payload = {
        "event": "NEW_VISITOR_REQUEST",
        "visitor_id": visitor.id,
        "pass_code": visitor.pass_code,
        "full_name": visitor.full_name,
        "company": visitor.company,
        "purpose": visitor.purpose,
        "host_employee_id": host.id,
        "status": visitor.status,
        "timestamp": datetime.utcnow().isoformat(),
    }
    await manager.broadcast_to_channel(f"user_{host.id}", event_payload)
    await manager.broadcast_to_channel("reception", event_payload)

    return {
        "message": "Visitor registered and unique QR pass generated",
        "visitor": serialize_visitor(visitor),
    }

def serialize_visitor(v: Visitor) -> dict:
    return {
        "id": v.id,
        "pass_code": v.pass_code,
        "full_name": v.full_name,
        "email": v.email,
        "phone": v.phone,
        "company": v.company,
        "purpose": v.purpose,
        "host_employee_id": v.host_employee_id,
        "host_employee_name": v.host_employee.name if v.host_employee else None,
        "status": v.status,
        "qr_code_base64": v.qr_code_base64,
        "scheduled_time": v.scheduled_time.isoformat() if v.scheduled_time else None,
        "check_in_time": v.check_in_time.isoformat() if v.check_in_time else None,
        "check_out_time": v.check_out_time.isoformat() if v.check_out_time else None,
        "created_at": v.created_at.isoformat() if v.created_at else None,
    }

# ==================== VISITOR HISTORY, SEARCH & FILTERS ====================
@app.get("/api/visitors")
def get_visitors(
    search: Optional[str] = Query(None, description="Search by visitor name, phone, company, or pass_code"),
    status_filter: Optional[str] = Query(None, alias="status"),
    date: Optional[str] = Query(None, description="Filter by YYYY-MM-DD"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Visitor)

    if current_user.role == "Employee":
        query = query.filter(Visitor.host_employee_id == current_user.id)

    if search:
        term = f"%{search}%"
        query = query.filter(
            or_(
                Visitor.full_name.ilike(term),
                Visitor.phone.ilike(term),
                Visitor.company.ilike(term),
                Visitor.pass_code.ilike(term),
            )
        )

    if status_filter:
        query = query.filter(Visitor.status == status_filter)

    if date:
        try:
            target_date = datetime.strptime(date, "%Y-%m-%d")
            next_day = target_date + timedelta(days=1)
            query = query.filter(Visitor.created_at >= target_date, Visitor.created_at < next_day)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    visitors = query.order_by(Visitor.created_at.desc()).all()
    return [serialize_visitor(v) for v in visitors]

@app.get("/api/visitors/{visitor_id}")
def get_visitor_detail(
    visitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    visitor = db.query(Visitor).filter(Visitor.id == visitor_id).first()
    if not visitor:
        raise HTTPException(status_code=404, detail="Visitor not found")
    if current_user.role == "Employee" and visitor.host_employee_id != current_user.id:
        raise HTTPException(status_code=403, detail="Unauthorized to view this visitor")
    return serialize_visitor(visitor)

@app.get("/api/visitors/pass/{pass_code}")
def verify_visitor_pass(
    pass_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    visitor = db.query(Visitor).filter(Visitor.pass_code == pass_code.upper()).first()
    if not visitor:
        raise HTTPException(status_code=404, detail="Visitor pass not found")
    return serialize_visitor(visitor)

# ==================== EMPLOYEE APPROVAL / REJECTION ====================
@app.put("/api/visitors/{visitor_id}/approve")
async def approve_or_reject_visitor(
    visitor_id: int,
    req: ApprovalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Employee", "Admin")),
):
    if req.status not in ["Approved", "Rejected"]:
        raise HTTPException(status_code=400, detail="Status must be 'Approved' or 'Rejected'")

    visitor = db.query(Visitor).filter(Visitor.id == visitor_id).first()
    if not visitor:
        raise HTTPException(status_code=404, detail="Visitor not found")

    if current_user.role == "Employee" and visitor.host_employee_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the assigned host employee or Admin can approve/reject")

    visitor.status = req.status
    db.commit()
    db.refresh(visitor)

    update_payload = {
        "event": "VISITOR_APPROVAL_UPDATE",
        "visitor_id": visitor.id,
        "pass_code": visitor.pass_code,
        "full_name": visitor.full_name,
        "status": visitor.status,
        "updated_by": current_user.name,
        "timestamp": datetime.utcnow().isoformat(),
    }
    await manager.broadcast_to_channel("reception", update_payload)
    await manager.broadcast_to_channel(f"user_{visitor.host_employee_id}", update_payload)

    return {
        "message": f"Visitor request {req.status.lower()}",
        "visitor": serialize_visitor(visitor),
    }

# ==================== CHECK-IN & CHECK-OUT ====================
@app.post("/api/visitors/{visitor_id}/check-in")
async def check_in_visitor(
    visitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Receptionist", "Admin")),
):
    visitor = db.query(Visitor).filter(Visitor.id == visitor_id).first()
    if not visitor:
        raise HTTPException(status_code=404, detail="Visitor not found")

    if visitor.status != "Approved":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot check in visitor with status '{visitor.status}'. Visitor must be Approved first.",
        )

    visitor.status = "Checked-In"
    visitor.check_in_time = datetime.utcnow()
    db.commit()
    db.refresh(visitor)

    payload = {
        "event": "VISITOR_CHECKED_IN",
        "visitor_id": visitor.id,
        "pass_code": visitor.pass_code,
        "full_name": visitor.full_name,
        "status": visitor.status,
        "check_in_time": visitor.check_in_time.isoformat(),
    }
    await manager.broadcast_to_channel("reception", payload)
    await manager.broadcast_to_channel(f"user_{visitor.host_employee_id}", payload)

    return {"message": "Visitor checked in successfully", "visitor": serialize_visitor(visitor)}

@app.post("/api/visitors/{visitor_id}/check-out")
async def check_out_visitor(
    visitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Receptionist", "Admin")),
):
    visitor = db.query(Visitor).filter(Visitor.id == visitor_id).first()
    if not visitor:
        raise HTTPException(status_code=404, detail="Visitor not found")

    if visitor.status != "Checked-In":
        raise HTTPException(status_code=400, detail="Visitor is not currently checked in")

    visitor.status = "Checked-Out"
    visitor.check_out_time = datetime.utcnow()
    db.commit()
    db.refresh(visitor)

    payload = {
        "event": "VISITOR_CHECKED_OUT",
        "visitor_id": visitor.id,
        "pass_code": visitor.pass_code,
        "full_name": visitor.full_name,
        "status": visitor.status,
        "check_out_time": visitor.check_out_time.isoformat(),
    }
    await manager.broadcast_to_channel("reception", payload)
    await manager.broadcast_to_channel(f"user_{visitor.host_employee_id}", payload)

    return {"message": "Visitor checked out successfully", "visitor": serialize_visitor(visitor)}

# ==================== ADMIN DASHBOARD & STAFF MANAGEMENT ====================
@app.get("/api/admin/stats")
def get_admin_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Receptionist")),
):
    now = datetime.utcnow()
    start_of_day = datetime(now.year, now.month, now.day)
    start_of_week = start_of_day - timedelta(days=now.weekday())

    total_visitors = db.query(Visitor).count()
    active_visitors = db.query(Visitor).filter(Visitor.status == "Checked-In").count()
    pending_approvals = db.query(Visitor).filter(Visitor.status == "Pending").count()
    daily_visitors = db.query(Visitor).filter(Visitor.created_at >= start_of_day).count()
    weekly_visitors = db.query(Visitor).filter(Visitor.created_at >= start_of_week).count()

    total_employees = db.query(User).filter(User.role == "Employee").count()
    total_receptionists = db.query(User).filter(User.role == "Receptionist").count()

    return {
        "total_visitors": total_visitors,
        "currently_active_visitors": active_visitors,
        "pending_approvals": pending_approvals,
        "daily_visitors": daily_visitors,
        "weekly_visitors": weekly_visitors,
        "total_employees": total_employees,
        "total_receptionists": total_receptionists,
    }

@app.get("/api/admin/users")
def list_all_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin")),
):
    users = db.query(User).order_by(User.created_at.desc()).all()
    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "department": u.department,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]

@app.post("/api/admin/users", status_code=201)
def create_staff_user(
    req: StaffCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin")),
):
    if req.role not in ["Employee", "Receptionist", "Admin"]:
        raise HTTPException(status_code=400, detail="Role must be Admin, Receptionist, or Employee")

    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=400, detail="Email already exists")

    user = User(
        name=req.name,
        email=req.email,
        hashed_password=get_password_hash(req.password),
        role=req.role,
        department=req.department or "General",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"message": f"{req.role} created successfully", "id": user.id, "email": user.email, "role": user.role}

@app.put("/api/admin/users/{user_id}")
def update_staff_user(
    user_id: int,
    req: StaffUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin")),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if req.name is not None:
        user.name = req.name
    if req.role is not None and req.role in ["Admin", "Receptionist", "Employee"]:
        user.role = req.role
    if req.department is not None:
        user.department = req.department
    if req.is_active is not None:
        user.is_active = req.is_active

    db.commit()
    return {"message": "User updated successfully"}

@app.delete("/api/admin/users/{user_id}")
def delete_staff_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin")),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own Admin account")

    db.delete(user)
    db.commit()
    return {"message": "User deleted successfully"}

# ==================== REAL-TIME WEBSOCKETS ====================
@app.websocket("/ws/{channel}")
async def websocket_endpoint(websocket: WebSocket, channel: str):
    await manager.connect(websocket, channel)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, channel)
