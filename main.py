# ==========================================
# 1 IMPORTS
# ==========================================
import os
import re
import json
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
import bcrypt
from fastapi import Depends, FastAPI, HTTPException, Request, status, UploadFile, File
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, or_
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import Session, sessionmaker

# Monkey-patch passlib compatibility with bcrypt 4.1+
if not hasattr(bcrypt, "__about__"):
    class FakeAbout:
        __version__ = bcrypt.__version__
    bcrypt.__about__ = FakeAbout()

# ==========================================
# 2 CONFIGURATION
# ==========================================
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "7a8f9c2d3b1e4a5f6c7b8a90e1f2d3c4b5a6f7e8d9c0b1a2f3e4d5c6b7a8f9c2")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

DATABASE_URL = "sqlite:///./collegepilot.db"
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
UPLOAD_DIR = "uploads"

os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(
    title="CollegePilot Backend",
    description="Production-grade operating system backend powered by an AI Document Generation Engine.",
    version="1.2.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==========================================
# 3 DATABASE
# ==========================================
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ==========================================
# 4 SQLALCHEMY MODELS
# ==========================================
class UserModel(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class StudentProfileModel(Base):
    __tablename__ = "student_profiles"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    graduation_year = Column(Integer, nullable=True)
    school = Column(String, nullable=True)
    grade = Column(Integer, nullable=True)
    
    # --- Academics Section ---
    GPA = Column(Float, nullable=True)
    SAT = Column(Integer, nullable=True)
    ACT = Column(Integer, nullable=True)
    coursework = Column(Text, nullable=True)
    aps = Column(Text, nullable=True)  
    ap_courses = Column(Text, nullable=True)
    honors_courses = Column(Text, nullable=True)
    ib_courses = Column(Text, nullable=True)
    current_courses = Column(Text, nullable=True)
    class_rank = Column(String, nullable=True)
    
    intended_major = Column(String, nullable=True)
    dream_university = Column(String, nullable=True)
    strengths = Column(Text, nullable=True)
    weaknesses = Column(Text, nullable=True)
    interests = Column(Text, nullable=True)
    onboarding_completed = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class ActivityModel(Base):
    __tablename__ = "activities"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    category = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    organization = Column(String, nullable=True)
    leadership_role = Column(String, nullable=True)
    start_date = Column(String, nullable=True)
    end_date = Column(String, nullable=True)
    weekly_hours = Column(Integer, nullable=True, default=0)
    achievements = Column(Text, nullable=True)
    skills = Column(String, nullable=True)
    reflection = Column(Text, nullable=True)
    evidence_link = Column(String, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class ProjectModel(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    problem = Column(Text, nullable=True)
    solution = Column(Text, nullable=True)
    technologies = Column(String, nullable=True)
    github_url = Column(String, nullable=True)
    demo_url = Column(String, nullable=True)
    impact = Column(Text, nullable=True)
    lessons = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class GoalModel(Base):
    __tablename__ = "goals"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    deadline = Column(String, nullable=True)
    completed = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class DocumentModel(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    type = Column(String, nullable=False)  # "Resume", "Applications", "Essays"
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    
    # --- Document Generation Fields ---
    version = Column(Integer, default=1, nullable=False)
    status = Column(String, default="fresh", nullable=False)  # fresh, stale, generating
    change_summary = Column(Text, nullable=True)
    last_generated = Column(DateTime, nullable=True)
    last_updated = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    source_hash = Column(String, nullable=True)

    # --- Structured JSON Architecture Extensions ---
    content_json = Column(Text, nullable=True)
    rendered_content = Column(Text, nullable=True)
    render_type = Column(String, nullable=True)

class ChatHistoryModel(Base):
    __tablename__ = "chat_histories"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class UploadedFileModel(Base):
    __tablename__ = "uploaded_files"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    filename = Column(String, nullable=False)
    filepath = Column(String, nullable=False)
    content_type = Column(String, nullable=False)
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

# ==========================================
# 5 PYDANTIC SCHEMAS
# ==========================================
class ApiResponse(BaseModel):
    success: bool
    message: str
    data: Optional[Any] = None

class UserRegister(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6)

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class TokenData(BaseModel):
    user_id: int

class StudentProfileBase(BaseModel):
    graduation_year: Optional[int] = None
    school: Optional[str] = None
    grade: Optional[int] = None
    intended_major: Optional[str] = None
    dream_university: Optional[str] = None
    strengths: Optional[str] = None
    weaknesses: Optional[str] = None
    interests: Optional[str] = None
    coursework: Optional[str] = None
    aps: Optional[str] = None
    
    # --- Academics Structural Inputs ---
    GPA: Optional[float] = None
    SAT: Optional[int] = None
    ACT: Optional[int] = None
    ap_courses: Optional[str] = None
    honors_courses: Optional[str] = None
    ib_courses: Optional[str] = None
    current_courses: Optional[str] = None
    class_rank: Optional[str] = None

    @field_validator('GPA')
    @classmethod
    def check_gpa(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and (v < 0.0 or v > 5.0):
            raise ValueError('GPA must exist strictly within the 0.0 to 5.0 bound.')
        return v

    @field_validator('SAT')
    @classmethod
    def check_sat(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and (v < 400 or v > 1600):
            raise ValueError('SAT score must be located within the standard 400 to 1600 band.')
        return v

class StudentProfileCreate(StudentProfileBase):
    pass

class StudentProfileResponse(StudentProfileBase):
    id: int
    user_id: int
    onboarding_completed: bool
    created_at: datetime
    class Config:
        from_attributes = True

class ActivityBase(BaseModel):
    title: str = Field(..., min_length=1)
    category: str
    description: Optional[str] = None
    organization: Optional[str] = None
    leadership_role: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    weekly_hours: Optional[int] = 0
    achievements: Optional[str] = None
    skills: Optional[str] = None
    reflection: Optional[str] = None
    evidence_link: Optional[str] = None

class ActivityCreate(ActivityBase):
    pass

class ActivityResponse(ActivityBase):
    id: int
    user_id: int
    created_at: datetime
    class Config:
        from_attributes = True

class ProjectBase(BaseModel):
    title: str = Field(..., min_length=1)
    description: Optional[str] = None
    problem: Optional[str] = None
    solution: Optional[str] = None
    technologies: Optional[str] = None
    github_url: Optional[str] = None
    demo_url: Optional[str] = None
    impact: Optional[str] = None
    lessons: Optional[str] = None

class ProjectCreate(ProjectBase):
    pass

class ProjectResponse(ProjectBase):
    id: int
    user_id: int
    created_at: datetime
    class Config:
        from_attributes = True

class GoalBase(BaseModel):
    title: str = Field(..., min_length=1)
    description: Optional[str] = None
    deadline: Optional[str] = None
    completed: bool = False

class GoalCreate(GoalBase):
    pass

class GoalResponse(GoalBase):
    id: int
    user_id: int
    created_at: datetime
    class Config:
        from_attributes = True

class DocumentBase(BaseModel):
    title: str = Field(..., min_length=1)
    type: str
    content: str

class DocumentCreate(DocumentBase):
    pass

class DocumentResponse(BaseModel):
    id: int
    user_id: int
    title: str
    type: str
    content: str
    version: int
    status: str
    change_summary: Optional[str] = None
    last_generated: Optional[datetime] = None
    last_updated: Optional[datetime] = None
    source_hash: Optional[str] = None
    created_at: datetime
    content_json: Optional[str] = None
    rendered_content: Optional[str] = None
    render_type: Optional[str] = None
    class Config:
        from_attributes = True

class OnboardingStep1Input(BaseModel):
    grade: Optional[int] = None
    graduation_year: Optional[int] = None
    school: Optional[str] = None
    dream_university: Optional[str] = None
    intended_major: Optional[str] = None

class OnboardingStep2Input(BaseModel):
    GPA: Optional[float] = None
    SAT: Optional[int] = None
    ACT: Optional[int] = None
    coursework: Optional[str] = None
    aps: Optional[str] = None
    ap_courses: Optional[str] = None
    honors_courses: Optional[str] = None
    ib_courses: Optional[str] = None
    current_courses: Optional[str] = None
    class_rank: Optional[str] = None
    strengths: Optional[str] = None
    weaknesses: Optional[str] = None
    interests: Optional[str] = None

    @field_validator('GPA')
    @classmethod
    def check_gpa(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and (v < 0.0 or v > 5.0):
            raise ValueError('GPA must exist strictly within the 0.0 to 5.0 bound.')
        return v

    @field_validator('SAT')
    @classmethod
    def check_sat(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and (v < 400 or v > 1600):
            raise ValueError('SAT score must be located within the standard 400 to 1600 band.')
        return v

class AiInput(BaseModel):
    feature: str
    input: Dict[str, Any] = {}

class UploadedFileResponse(BaseModel):
    id: int
    filename: str
    filepath: str
    content_type: str
    url: str
    uploaded_at: datetime
    class Config:
        from_attributes = True

# --- NEW STRUCTURED PIPELINE VALIDATION SCHEMAS ---
class ResumePersonalInformation(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None
    linkedin: Optional[str] = None

class ResumeEducation(BaseModel):
    school: Optional[str] = None
    graduation_year: Optional[int] = None
    gpa: Optional[float] = None
    sat: Optional[int] = None
    act: Optional[int] = None
    coursework: Optional[List[str]] = None

class ResumeExperience(BaseModel):
    title: Optional[str] = None
    organization: Optional[str] = None
    location: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    description: Optional[List[str]] = None

class ResumeProject(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    technologies: Optional[List[str]] = None
    impact: Optional[str] = None

class ResumeTechnicalSkills(BaseModel):
    languages: Optional[List[str]] = None
    frameworks_tools: Optional[List[str]] = None
    general: Optional[List[str]] = None

class ResumeOutput(BaseModel):
    personal_information: ResumePersonalInformation
    professional_summary: Optional[str] = None
    education: ResumeEducation
    experience: List[ResumeExperience] = []
    projects: List[ResumeProject] = []
    technical_skills: ResumeTechnicalSkills
    awards: List[str] = []
    leadership: List[str] = []

class ApplicationPersonalInformation(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None
    dob: Optional[str] = None

class ApplicationContactInformation(BaseModel):
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None

class ApplicationEducation(BaseModel):
    current_school: Optional[str] = None
    gpa: Optional[float] = None
    class_rank: Optional[str] = None

class ApplicationActivity(BaseModel):
    activity_type: Optional[str] = None
    position: Optional[str] = None
    organization: Optional[str] = None
    description: Optional[str] = None
    participation_years: Optional[List[str]] = None
    timing: Optional[str] = None
    hours_per_week: Optional[int] = None
    weeks_per_year: Optional[int] = None

class ApplicationHonor(BaseModel):
    title: Optional[str] = None
    grade_level: Optional[List[str]] = None
    recognition_level: Optional[str] = None

class ApplicationTesting(BaseModel):
    sat_highest_math: Optional[int] = None
    sat_highest_reading: Optional[int] = None
    act_highest_composite: Optional[int] = None

class ApplicationFamily(BaseModel):
    parents_status: Optional[str] = None

class ApplicationOutput(BaseModel):
    personal_information: ApplicationPersonalInformation
    contact_information: ApplicationContactInformation
    education: ApplicationEducation
    activities: List[ApplicationActivity] = []
    honors: List[ApplicationHonor] = []
    testing: Optional[ApplicationTesting] = None
    family: Optional[ApplicationFamily] = None
    languages: List[str] = []
    demographics: Optional[Dict[str, Any]] = None
    additional_information: Optional[str] = None

class EssayPersonalStatement(BaseModel):
    title: Optional[str] = None
    hook: Optional[str] = None
    body: List[str] = []
    ending: Optional[str] = None

class SupplementalEssay(BaseModel):
    prompt: Optional[str] = None
    response: Optional[str] = None

class EssayOutput(BaseModel):
    personal_statement: EssayPersonalStatement
    supplementals: List[SupplementalEssay] = []
    essay_topics: List[str] = []

# ==========================================
# 6 AUTHENTICATION
# ==========================================
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta if expires_delta else timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> UserModel:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing user security signature inside active bearer token context."
            )
        token_data = TokenData(user_id=int(user_id))
    except (JWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session signature is corrupt or expired. Please reauthenticate."
        )
    
    user = db.query(UserModel).filter(UserModel.id == token_data.user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The target user account bound to this identity vector was not found."
        )
    return user

# ==========================================
# 7 UTILITY & STATE INVALIDATION FUNCTIONS
# ==========================================
def calculate_application_score(profile: Optional[StudentProfileModel], activities_count: int, projects_count: int, goals_completed: int) -> int:
    score = 40
    if profile:
        completeness_checks = [
            profile.school, profile.graduation_year, profile.intended_major, 
            profile.dream_university, profile.strengths, profile.interests
        ]
        completed_fields = sum(1 for field in completeness_checks if field)
        score += int((completed_fields / len(completeness_checks)) * 20)
        if profile.GPA and profile.GPA >= 3.5:
            score += 10
        if (profile.SAT and profile.SAT >= 1350) or (profile.ACT and profile.ACT >= 29):
            score += 10
    score += min(activities_count * 5, 25)
    score += min(projects_count * 8, 25)
    score += min(goals_completed * 2, 10)
    return min(score, 100)

def calculate_profile_completion(profile: Optional[StudentProfileModel]) -> int:
    if not profile:
        return 0
    fields = [
        profile.graduation_year, profile.school, profile.grade, profile.GPA,
        profile.SAT, profile.ACT, profile.intended_major, profile.dream_university,
        profile.strengths, profile.weaknesses, profile.interests, profile.coursework, profile.aps
    ]
    filled = sum(1 for f in fields if f is not None and str(f).strip() != "")
    return int((filled / len(fields)) * 100)

def parse_comma_separated_list(text: Optional[str]) -> List[str]:
    if not text:
        return []
    return [item.strip() for item in text.split(",") if item.strip()]

def compute_source_hash(user_id: int, doc_type: str, db: Session) -> str:
    """Calculates a deterministic unique checksum representing current data state dependencies."""
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == user_id).first()
    activities = db.query(ActivityModel).filter(ActivityModel.user_id == user_id).all()
    projects = db.query(ProjectModel).filter(ProjectModel.user_id == user_id).all()
    
    state_block = {}
    if profile:
        state_block["profile"] = {
            "GPA": profile.GPA, "SAT": profile.SAT, "ACT": profile.ACT, "coursework": profile.coursework,
            "aps": profile.aps, "ap_courses": profile.ap_courses, "honors_courses": profile.honors_courses,
            "ib_courses": profile.ib_courses, "current_courses": profile.current_courses, "class_rank": profile.class_rank,
            "intended_major": profile.intended_major, "dream_university": profile.dream_university
        }
    state_block["activities"] = [{"t": a.title, "d": a.description, "ac": a.achievements} for a in activities]
    state_block["projects"] = [{"t": p.title, "d": p.description, "i": p.impact} for p in projects]
    
    if doc_type == "Essays":
        goals = db.query(GoalModel).filter(GoalModel.user_id == user_id).all()
        uploads = db.query(UploadedFileModel).filter(UploadedFileModel.user_id == user_id).all()
        state_block["goals"] = [{"t": g.title, "c": g.completed} for g in goals]
        state_block["uploads"] = [u.filename for u in uploads]
        
    serialized_state = json.dumps(state_block, sort_keys=True, default=str)
    return hashlib.sha256(serialized_state.encode("utf-8")).hexdigest()

def invalidate_documents(user_id: int, db: Session, affected_types: List[str]):
    """Marks targeted active generated engine resources as stale when underlying state data shifts."""
    docs = db.query(DocumentModel).filter(DocumentModel.user_id == user_id).all()
    mapped_docs = {d.type: d for d in docs}
    
    for doc_type in affected_types:
        if doc_type in mapped_docs:
            target_doc = mapped_docs[doc_type]
            current_computed = compute_source_hash(user_id, doc_type, db)
            if target_doc.source_hash != current_computed:
                target_doc.status = "stale"
        else:
            new_placeholder = DocumentModel(
                user_id=user_id,
                title=f"My Generated {doc_type}",
                type=doc_type,
                content="Document pipeline initialized. Awaiting engine activation execution trigger.",
                status="stale",
                version=1,
                source_hash=""
            )
            db.add(new_placeholder)
    db.commit()

# ==========================================
# 8 AI GENERATION CORE IMPLEMENTATION
# ==========================================
def run_groq_inference(system_prompt: str, contextual_payload: str) -> str:
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": contextual_payload}
        ],
        "temperature": 0.15,
        "response_format": {"type": "json_object"}
    }
    try:
        with httpx.Client(timeout=60.0) as client:
            response = client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    except Exception as e:
        return json.dumps({"error": str(e)})

def try_parse_structured_json(raw_text: str) -> dict:
    try:
        cleaned = raw_text.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        return json.loads(cleaned.strip())
    except Exception:
        return {"error": "JSON Parsing failure context verification criteria unfulfilled."}

def build_student_context_map(user_id: int, db: Session) -> dict:
    # Retained explicitly for continuous compatibility with Section 9 fallback modular /ai dispatch selectors
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == user_id).first()
    activities = db.query(ActivityModel).filter(ActivityModel.user_id == user_id).all()
    projects = db.query(ProjectModel).filter(ProjectModel.user_id == user_id).all()
    return {
        "profile": {"GPA": profile.GPA if profile else None, "dream_university": profile.dream_university if profile else None},
        "activities": [{"title": a.title} for a in activities],
        "projects": [{"title": p.title} for p in projects]
    }

def build_generation_context(user_id: int, db: Session) -> dict:
    """Assembles a highly integrated and structural shared optimization dataset map to power modular workflows."""
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == user_id).first()
    activities = db.query(ActivityModel).filter(ActivityModel.user_id == user_id).all()
    projects = db.query(ProjectModel).filter(ProjectModel.user_id == user_id).all()
    goals = db.query(GoalModel).filter(GoalModel.user_id == user_id).all()
    uploads = db.query(UploadedFileModel).filter(UploadedFileModel.user_id == user_id).all()
    
    achievements, leadership = [], []
    for act in activities:
        if act.achievements:
            achievements.append(f"{act.title}: {act.achievements}")
        if act.leadership_role:
            leadership.append(f"{act.leadership_role} at {act.organization or act.title}")
    for proj in projects:
        if proj.impact:
            achievements.append(f"Project '{proj.title}' Impact: {proj.impact}")

    return {
        "Student": {"id": user_id, "full_name": user.full_name if user else "", "email": user.email if user else ""},
        "Profile": {
            "graduation_year": profile.graduation_year if profile else None,
            "school": profile.school if profile else None,
            "grade": profile.grade if profile else None,
            "GPA": profile.GPA if profile else None,
            "SAT": profile.SAT if profile else None,
            "ACT": profile.ACT if profile else None,
            "intended_major": profile.intended_major if profile else None,
            "dream_university": profile.dream_university if profile else None,
            "coursework": profile.coursework if profile else None,
            "ap_courses": profile.ap_courses if profile else None,
            "honors_courses": profile.honors_courses if profile else None,
            "ib_courses": profile.ib_courses if profile else None,
            "current_courses": profile.current_courses if profile else None,
            "class_rank": profile.class_rank if profile else None
        },
        "Projects": [{"title": p.title, "description": p.description, "problem": p.problem, "solution": p.solution, "technologies": p.technologies, "impact": p.impact, "lessons": p.lessons} for p in projects],
        "Activities": [{"title": a.title, "category": a.category, "description": a.description, "organization": a.organization, "leadership_role": a.leadership_role, "start_date": a.start_date, "end_date": a.end_date, "weekly_hours": a.weekly_hours, "achievements": a.achievements, "skills": a.skills, "reflection": a.reflection} for a in activities],
        "Goals": [{"title": g.title, "description": g.description, "deadline": g.deadline, "completed": g.completed} for g in goals],
        "Uploads": [u.filename for u in uploads],
        "Statistics": {"total_activities": len(activities), "total_projects": len(projects), "completed_goals": sum(1 for g in goals if g.completed)},
        "Strengths": parse_comma_separated_list(profile.strengths if profile else ""),
        "Weaknesses": parse_comma_separated_list(profile.weaknesses if profile else ""),
        "Achievements": achievements,
        "Leadership": leadership
    }

def generate_resume(context: dict) -> dict:
    system_prompt = (
        "You are an elite academic resume copywriter. Analyze the context and produce a structured JSON schema mapping document.\n"
        "Rules:\n1. Base parameters ONLY on provided data context. Never invent parameters or exaggerate items.\n"
        "2. If values are missing or unconfigured, set the target field to null. Do NOT input descriptive text warnings.\n"
        "Output strict JSON following this precise key structure:\n"
        "{\n"
        '  "personal_information": {"full_name": "...", "email": "...", "phone": null, "location": null, "linkedin": null},\n'
        '  "professional_summary": "Summary statement...",\n'
        '  "education": {"school": "...", "graduation_year": 2027, "gpa": 4.0, "sat": null, "act": null, "coursework": ["Class A"]},\n'
        '  "experience": [{"title": "...", "organization": "...", "location": null, "start_date": null, "end_date": null, "description": ["bullet 1"]}],\n'
        '  "projects": [{"title": "...", "description": "...", "technologies": ["Python"], "impact": "..."}],\n'
        '  "technical_skills": {"languages": ["Python"], "frameworks_tools": [], "general": []},\n'
        '  "awards": [], "leadership": []\n'
        "}"
    )
    raw = run_groq_inference(system_prompt, json.dumps(context))
    parsed = try_parse_structured_json(raw)
    try:
        return ResumeOutput.model_validate(parsed).model_dump()
    except Exception:
        raw = run_groq_inference(system_prompt, json.dumps(context) + "\n\nCRITICAL: Previous generation failed strict model parsing validations. Rectify object properties structure completely.")
        return ResumeOutput.model_validate(try_parse_structured_json(raw)).model_dump()

def generate_application(context: dict) -> dict:
    system_prompt = (
        "You are an expert college application architect. Synthesize context data into a clean structured Common Application profile layout.\n"
        "Rules:\n1. Never write fictional assertions. Map profile indices to real attributes.\n"
        "2. If empty fields exist, default value explicitly to null instead of descriptive strings.\n"
        "Output strict JSON following this precise key structure:\n"
        "{\n"
        '  "personal_information": {"first_name": "...", "last_name": "...", "gender": null, "dob": null},\n'
        '  "contact_information": {"email": "...", "phone": null, "address": null},\n'
        '  "education": {"current_school": "...", "gpa": 4.0, "class_rank": null},\n'
        '  "activities": [{"activity_type": "...", "position": "...", "organization": "...", "description": "...", "participation_years": ["11"], "timing": null, "hours_per_week": 5, "weeks_per_year": 10}],\n'
        '  "honors": [{"title": "...", "grade_level": ["12"], "recognition_level": "National"}],\n'
        '  "testing": {"sat_highest_math": null, "sat_highest_reading": null, "act_highest_composite": null},\n'
        '  "family": {"parents_status": null}, "languages": [], "demographics": null, "additional_information": null\n'
        "}"
    )
    raw = run_groq_inference(system_prompt, json.dumps(context))
    parsed = try_parse_structured_json(raw)
    try:
        return ApplicationOutput.model_validate(parsed).model_dump()
    except Exception:
        raw = run_groq_inference(system_prompt, json.dumps(context) + "\n\nCRITICAL: Previous structure failed schema constraint. Repair validation errors.")
        return ApplicationOutput.model_validate(try_parse_structured_json(raw)).model_dump()

def generate_essay(context: dict) -> dict:
    system_prompt = (
        "You are an expert college admissions essay coach. Compile comprehensive personal statement drafts, thematic structures, and response outlines.\n"
        "Rules:\n1. Base themes completely upon recorded experiences or projects inside the payload. Do not formulate fictional occurrences.\n"
        "2. If context points are absent, return null parameters.\n"
        "Output strict JSON following this precise key structure:\n"
        "{\n"
        '  "personal_statement": {"title": "Narrative Theme Title", "hook": "Hook line...", "body": ["Paragraph 1 Text...", "Paragraph 2 Text..."], "ending": "Conclusion..."},'
        '  "supplementals": [{"prompt": "Prompt description...", "response": "Response blueprint text..."}],\n'
        '  "essay_topics": ["Suggested outline focus A"]\n'
        "}"
    )
    raw = run_groq_inference(system_prompt, json.dumps(context))
    parsed = try_parse_structured_json(raw)
    try:
        return EssayOutput.model_validate(parsed).model_dump()
    except Exception:
        raw = run_groq_inference(system_prompt, json.dumps(context) + "\n\nCRITICAL: Object payload tracking failed Pydantic matching criteria. Return completely safe format now.")
        return EssayOutput.model_validate(try_parse_structured_json(raw)).model_dump()

def render_resume_latex(data: dict) -> str:
    p = data.get("personal_information", {})
    e = data.get("education", {})
    def safe(val): return str(val or "").replace("&", r"\&").replace("%", r"\%").replace("$", r"\$").replace("#", r"\#")
    
    exp_tex = ""
    for exp in data.get("experience", []):
        bullets = "\n".join([f"  \\item {safe(b)}" for b in exp.get("description", []) if b])
        exp_tex += f"\\textbf{{{safe(exp.get('title'))}}} - {safe(exp.get('organization'))} ({safe(exp.get('start_date'))} -- {safe(exp.get('end_date'))})\\\\\n\\begin{{itemize}}\n{bullets}\n\\end{{itemize}}\n"
        
    proj_tex = ""
    for prj in data.get("projects", []):
        techs = ", ".join(prj.get("technologies", [])) if isinstance(prj.get("technologies"), list) else ""
        proj_tex += f"\\textbf{{{safe(prj.get('title'))}}} [{safe(techs)}]\\\\\n{safe(prj.get('description'))}\\\\\n\\textit{{Impact: {safe(prj.get('impact'))}}}\\\\\n"

    sk = data.get("technical_skills", {})
    return rf"""\documentclass[11pt,a4paper]{{article}}
\usepackage[utf8]{{inputenc}}
\usepackage{{geometry}}
\geometry{{margin=0.75in}}
\begin{document}
\begin{center}
    {{\LARGE \textbf{{{safe(p.get("full_name"))}}}}} \\
    Email: {safe(p.get("email"))} | Location: {safe(p.get("location"))} | LinkedIn: {safe(p.get("linkedin"))}
\end{center}
\section*{{Summary}}
{safe(data.get("professional_summary"))}
\section*{{Education}}
\textbf{{{safe(e.get("school"))}}} \hfill Graduation: {safe(e.get("graduation_year"))}\\\\
GPA: {safe(e.get("gpa"))} | SAT: {safe(e.get("sat"))} | ACT: {safe(e.get("act"))}\\\\
Coursework: {safe(", ".join(e.get("coursework" ) or []))}
\section*{{Experience}}
{exp_tex if exp_tex else "No verified listings."}
\section*{{Projects}}
{proj_tex if proj_tex else "No technical records."}
\section*{{Skills}}
\textbf{{Languages:}} {safe(", ".join(sk.get("languages") or []))} \\
\textbf{{Tools:}} {safe(", ".join(sk.get("frameworks_tools") or []))}
\end{document}"""

def render_common_app_html(data: dict) -> str:
    p = data.get("personal_information", {})
    c = data.get("contact_information", {})
    e = data.get("education", {})
    
    act_html = ""
    for act in data.get("activities", []):
        act_html += f"<div class='item'><strong>{act.get('position')}</strong> at {act.get('organization')}<br/>{act.get('description')}<br/><small>Hours: {act.get('hours_per_week')}/wk, Weeks: {act.get('weeks_per_year')}/yr</small></div>"
        
    honor_html = "".join([f"<div>🏆 {h.get('title')} - Level: {h.get('recognition_level')}</div>" for h in data.get("honors", [])])
    
    return f"""<!DOCTYPE html><html><head><style>body{{font-family:sans-serif;margin:30px;color:#333;}}.sec{{border:1px solid #eee;padding:15px;margin-bottom:15px;border-radius:4px;}}h3{{margin-top:0;color:#2c3e50;}}.item{{margin-bottom:10px;padding-bottom:5px;border-bottom:1px dashed #eee;}}</style></head><body>
    <h2>Common Application Profile Architecture Document</h2>
    <div class='sec'><h3>Profile Information</h3>Name: {p.get("first_name")} {p.get("last_name")}<br/>Email: {c.get("email")}<br/>Phone: {c.get("phone")}</div>
    <div class='sec'><h3>Academic Baseline</h3>School: {e.get("current_school")}<br/>GPA: {e.get("gpa")} | Rank: {e.get("class_rank")}</div>
    <div class='sec'><h3>Activities Matrix</h3>{act_html if act_html else "No extra-curricular records loaded."}</div>
    <div class='sec'><h3>Honors & Achievements</h3>{honor_html if honor_html else "No special distinctions noted."}</div>
    <div class='sec'><h3>Additional Information</h3><p>{data.get("additional_information") or "No additional programmatic contextual elements defined."}</p></div>
    </body></html>"""

def render_essay_html(data: dict) -> str:
    ps = data.get("personal_statement", {})
    body_html = "".join([f"<p style='text-indent:30px;'>{p}</p>" for p in ps.get("body", []) if p])
    
    sup_html = ""
    for sup in data.get("supplementals", []):
        sup_html += f"<div style='background:#f9f9f9;padding:10px;margin-bottom:10px;border-left:3px solid #34495e;'><strong>Prompt:</strong> {sup.get('prompt')}<br/><p>{sup.get('response')}</p></div>"
        
    topics_html = "".join([f"<li>{t}</li>" for t in data.get("essay_topics", []) if t])
    
    return f"""<!DOCTYPE html><html><head><style>body{{font-family:'Georgia',serif;line-height:1.7;margin:40px;color:#222;max-width:800px;}}h2,h3{{font-family:sans-serif;color:#2c3e50;}}</style></head><body>
    <h2>Admissions Strategic Essay Compilation Portfolio</h2>
    <div style='border-bottom:2px solid #eee;padding-bottom:20px;margin-bottom:20px;'>
        <h3>Personal Statement Concept Draft: {ps.get("title", "Untitled Narrative")}</h3>
        <p><i><strong>Hook:</strong> {ps.get("hook")}</i></p>
        {body_html if body_html else "<p>No body paragraphs compiled.</p>"}
        <p><strong>Ending Resolution:</strong> {ps.get("ending")}</p>
    </div>
    <h3>Institutional Supplemental Modules</h3>{sup_html if sup_html else "<p>No supplementary structures configured.</p>"}
    <h3>Recommended Analytical Angles</h3><ul>{topics_html if topics_html else "<li>No alternative topics suggested.</li>"}</ul>
    </body></html>"""

def save_document(user_id: int, doc_type: str, json_data: dict, rendered_txt: str, render_type: str, db: Session):
    doc = db.query(DocumentModel).filter(DocumentModel.user_id == user_id, DocumentModel.type == doc_type).first()
    if not doc:
        doc = DocumentModel(user_id=user_id, title=f"My Generated {doc_type}", type=doc_type, version=1)
        db.add(doc)
    doc.content_json = json.dumps(json_data, default=str)
    doc.rendered_content = rendered_txt
    doc.render_type = render_type
    doc.content = rendered_txt  
    doc.status = "fresh"
    doc.version += 1
    doc.last_generated = datetime.now(timezone.utc)
    doc.source_hash = compute_source_hash(user_id, doc_type, db)
    db.commit()

def execute_profile_upsert(user_id: int, data: StudentProfileCreate, db: Session) -> StudentProfileModel:
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == user_id).first()
    if not profile:
        profile = StudentProfileModel(user_id=user_id, **data.model_dump())
        db.add(profile)
    else:
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(profile, key, value)
    db.commit()
    db.refresh(profile)
    invalidate_documents(user_id, db, ["Resume", "Applications", "Essays"])
    return profile

# ==========================================
# 9 API ROUTES & CONTROLLERS
# ==========================================
@app.get("/health", summary="System Health Status")
def health_check():
    return {
        "status": "healthy",
        "database": "connected",
        "groq": "configured" if GROQ_API_KEY else "unconfigured",
        "version": "1.2.0"
    }

# --- AUTH ROUTES ---
@app.post("/register", response_model=ApiResponse, summary="Register User")
def register_user(payload: UserRegister, db: Session = Depends(get_db)):
    existing_user = db.query(UserModel).filter(UserModel.email == payload.email).first()
    if existing_user:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "An account linked to this email address already exists.", "data": None}
        )
    new_user = UserModel(
        full_name=payload.full_name,
        email=payload.email,
        password_hash=get_password_hash(payload.password)
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return {"success": True, "message": "User account registration completed successfully.", "data": {"user_id": new_user.id}}

@app.post("/login", response_model=ApiResponse, summary="User Login")
def login_user(payload: UserLogin, db: Session = Depends(get_db)):
    user = db.query(UserModel).filter(UserModel.email == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        return JSONResponse(
            status_code=401,
            content={"success": False, "message": "Invalid email or password credential profile.", "data": None}
        )
    token = create_access_token(data={"sub": str(user.id)}, expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    return {
        "success": True,
        "message": "Authentication verification completed.",
        "data": {"access_token": token, "token_type": "bearer", "user_id": user.id}
    }

# --- ONBOARDING ENDPOINTS ---
@app.post("/onboarding/start", response_model=ApiResponse, summary="Start Progressive Onboarding")
def onboarding_start(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == current_user.id).first()
    if not profile:
        profile = StudentProfileModel(user_id=current_user.id, onboarding_completed=False)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return {
        "success": True,
        "message": "Progressive onboarding lifecycle successfully initialized.",
        "data": {
            "onboarding_status": "in_progress" if not profile.onboarding_completed else "completed",
            "current_step": 1
        }
    }

@app.post("/onboarding/step1", response_model=ApiResponse)
def onboarding_step1(payload: OnboardingStep1Input, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=400, detail="Profile session not initialized. Run /onboarding/start first.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications", "Essays"])
    return {"success": True, "message": "Personal information matrix saved successfully.", "data": {"next_step": 2}}

@app.post("/onboarding/step2", response_model=ApiResponse)
def onboarding_step2(payload: OnboardingStep2Input, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=400, detail="Profile session not initialized.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications", "Essays"])
    return {"success": True, "message": "Academic information footprints recorded cleanly.", "data": {"next_step": 3}}

@app.post("/onboarding/step3", response_model=ApiResponse)
def onboarding_step3(payload: List[ActivityCreate], current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    for act_data in payload:
        activity = ActivityModel(user_id=current_user.id, **act_data.model_dump())
        db.add(activity)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": f"Successfully loaded extracurricular active records.", "data": {"next_step": 4}}

@app.post("/onboarding/step4", response_model=ApiResponse)
def onboarding_step4(payload: List[ProjectCreate], current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    for proj_data in payload:
        project = ProjectModel(user_id=current_user.id, **proj_data.model_dump())
        db.add(project)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": f"Successfully mapped production projects down to registry.", "data": {"next_step": "complete"}}

@app.post("/onboarding/complete", response_model=ApiResponse)
def onboarding_complete(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=400, detail="Profile session context missing entirely.")
    profile.onboarding_completed = True
    db.commit()
    return {"success": True, "message": "Onboarding milestones met. Workspace parameters unlocked.", "data": {"completed": True, "redirect": "/dashboard"}}

# --- DASHBOARD ENDPOINT ---
@app.get("/dashboard", response_model=ApiResponse)
def get_dashboard_metrics(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = current_user.id
    profile = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == uid).first()
    act_count = db.query(ActivityModel).filter(ActivityModel.user_id == uid).count()
    proj_count = db.query(ProjectModel).filter(ProjectModel.user_id == uid).count()
    goals_met = db.query(GoalModel).filter(GoalModel.user_id == uid, GoalModel.completed == True).count()
    goals_remaining = db.query(GoalModel).filter(GoalModel.user_id == uid, GoalModel.completed == False).count()
    
    app_score = calculate_application_score(profile, act_count, proj_count, goals_met)
    profile_completion_pct = calculate_profile_completion(profile)
    
    recent_projects = db.query(ProjectModel).filter(ProjectModel.user_id == uid).order_by(ProjectModel.created_at.desc()).limit(3).all()
    recent_activities = db.query(ActivityModel).filter(ActivityModel.user_id == uid).order_by(ActivityModel.created_at.desc()).limit(3).all()
    next_tasks = db.query(GoalModel).filter(GoalModel.user_id == uid, GoalModel.completed == False).order_by(GoalModel.deadline.asc()).limit(5).all()
    
    recommended_actions = []
    if proj_count == 0:
        recommended_actions.append("Build a distinctive standalone engineering execution track project to anchor your profile execution evidence.")
    if profile and (profile.SAT is None and profile.ACT is None):
        recommended_actions.append("Configure standardized test score tracking slots (SAT/ACT) to fulfill benchmark index evaluation criteria.")
    if act_count == 0:
        recommended_actions.append("Log outstanding organizational or competitive club involvement to demonstrate domain leadership.")
    
    dashboard_data = {
        "user": {"id": current_user.id, "full_name": current_user.full_name, "email": current_user.email},
        "profile": StudentProfileResponse.model_validate(profile).model_dump() if profile else None,
        "application_score": app_score,
        "profile_completion": profile_completion_pct,
        "activities_count": act_count,
        "projects_count": proj_count,
        "goals_completed": goals_met,
        "recent_projects": [ProjectResponse.model_validate(p).model_dump() for p in recent_projects],
        "recent_activities": [ActivityResponse.model_validate(a).model_dump() for a in recent_activities],
        "next_tasks": [GoalResponse.model_validate(g).model_dump() for g in next_tasks],
        "weekly_progress": {"completed": goals_met, "remaining": goals_remaining},
        "strengths": parse_comma_separated_list(profile.strengths if profile else ""),
        "weaknesses": parse_comma_separated_list(profile.weaknesses if profile else ""),
        "recommended_actions": recommended_actions[:4]
    }
    return {"success": True, "message": "Dashboard runtime parameters queried successfully.", "data": dashboard_data}

# --- UNIFIED AI DISPATCHER ENDPOINT ---
@app.post("/ai", response_model=ApiResponse)
def unified_ai_endpoint(payload: AiInput, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = current_user.id
    feature = payload.feature.lower().strip()
    base_ctx = build_student_context_map(uid, db)
    
    if feature == "story":
        task_prompt = "Synthesize an authentic application narrative or personal statement theme outlining how my activities and technical projects align directly with my intended major."
        ai_verdict = run_groq_inference(task_prompt, str(base_ctx))
        return {"success": True, "message": "Admissions narrative mapping generation complete.", "data": {"narrative": ai_verdict}}
    elif feature == "roadmap":
        task_prompt = "Construct a distinct tactical plan separating weekly benchmarks and long-term priority profile recommendations to strengthen application weak spots before admission deadlines."
        ai_verdict = run_groq_inference(task_prompt, str(base_ctx))
        return {"success": True, "message": "Tactical timeline map successfully extracted.", "data": {"roadmap": ai_verdict}}
    elif feature == "chat":
        user_message = payload.input.get("message")
        if not user_message:
            return JSONResponse(status_code=400, content={"success": False, "message": "Chat message context cannot be blank.", "data": None})
        user_chat_node = ChatHistoryModel(user_id=uid, role="user", message=user_message)
        db.add(user_chat_node)
        db.commit()
        
        task_prompt = f"Respond accurately to the student's message using their profile data context. Message: {user_message}. Rule: Never hallucinate information outside of context data."
        ai_verdict = run_groq_inference(task_prompt, str(base_ctx))
        
        assistant_chat_node = ChatHistoryModel(user_id=uid, role="assistant", message=ai_verdict)
        db.add(assistant_chat_node)
        db.commit()
        return {"success": True, "message": "Inference chat response synthesized successfully.", "data": {"response": ai_verdict}}
    else:
        return JSONResponse(status_code=422, content={"success": False, "message": f"Requested modular routing feature value '{feature}' is unsupported.", "data": None})

# --- FILE WORKFLOWS ---
@app.post("/upload", response_model=ApiResponse)
def upload_file(file: UploadFile = File(...), current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    timestamp_prefix = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    sanitized_filename = f"{timestamp_prefix}_{file.filename.replace(' ', '_')}"
    target_filepath = os.path.join(UPLOAD_DIR, sanitized_filename)
    try:
        with open(target_filepath, "wb") as buffer:
            content = file.file.read()
            buffer.write(content)
    except Exception as e:
        return JSONResponse(status_code=500, content={"success": False, "message": f"File write sequence encountered disk error: {str(e)}", "data": None})

    db_file_record = UploadedFileModel(user_id=current_user.id, filename=file.filename, filepath=target_filepath, content_type=file.content_type)
    db.add(db_file_record)
    db.commit()
    db.refresh(db_file_record)
    
    invalidate_documents(current_user.id, db, ["Essays"])
    return {"success": True, "message": "File localized and cataloged inside storage engine seamlessly.", "data": {"id": db_file_record.id, "filename": db_file_record.filename, "filepath": db_file_record.filepath, "content_type": db_file_record.content_type, "url": f"/uploads/{sanitized_filename}", "uploaded_at": db_file_record.uploaded_at}}

@app.get("/uploads", response_model=ApiResponse)
def list_user_uploads(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    files = db.query(UploadedFileModel).filter(UploadedFileModel.user_id == current_user.id).all()
    out_list = [{"id": f.id, "filename": f.filename, "filepath": f.filepath, "content_type": f.content_type, "url": f"/uploads/{os.path.basename(f.filepath)}", "uploaded_at": f.uploaded_at} for f in files]
    return {"success": True, "message": "User document repository catalogs indexed successfully.", "data": out_list}

@app.delete("/uploads/{id}", response_model=ApiResponse)
def delete_user_upload(id: int, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    file_record = db.query(UploadedFileModel).filter(UploadedFileModel.id == id, UploadedFileModel.user_id == current_user.id).first()
    if not file_record:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target document trace could not be located.", "data": None})
    if os.path.exists(file_record.filepath):
        try: os.remove(file_record.filepath)
        except Exception: pass
    db.delete(file_record)
    db.commit()
    invalidate_documents(current_user.id, db, ["Essays"])
    return {"success": True, "message": "Document file allocation unit safely unlinked and wiped.", "data": None}

# --- PROFILE CRUD ---
@app.get("/profile", response_model=ApiResponse)
def get_profile(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == current_user.id).first()
    if not p:
        return {"success": True, "message": "No profile has been initialized yet.", "data": None}
    return {"success": True, "message": "Profile loaded.", "data": StudentProfileResponse.model_validate(p).model_dump()}

@app.post("/profile", response_model=ApiResponse)
def create_profile(payload: StudentProfileCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    res = execute_profile_upsert(current_user.id, payload, db)
    return {"success": True, "message": "Profile successfully saved.", "data": StudentProfileResponse.model_validate(res).model_dump()}

@app.put("/profile", response_model=ApiResponse)
def update_profile(payload: StudentProfileCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    res = execute_profile_upsert(current_user.id, payload, db)
    return {"success": True, "message": "Profile metrics updated successfully.", "data": StudentProfileResponse.model_validate(res).model_dump()}

@app.delete("/profile", response_model=ApiResponse)
def delete_profile(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(StudentProfileModel).filter(StudentProfileModel.user_id == current_user.id).first()
    if not p:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target profile could not be found.", "data": None})
    db.delete(p)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications", "Essays"])
    return {"success": True, "message": "Profile records purged successfully.", "data": None}

# --- ACTIVITIES CRUD ---
@app.get("/activities", response_model=ApiResponse)
def list_activities(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(ActivityModel).filter(ActivityModel.user_id == current_user.id).all()
    return {"success": True, "message": "Activities catalog found.", "data": [ActivityResponse.model_validate(i).model_dump() for i in items]}

@app.post("/activities", response_model=ApiResponse)
def create_activity(payload: ActivityCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = ActivityModel(user_id=current_user.id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": "Activity record logged successfully.", "data": ActivityResponse.model_validate(item).model_dump()}

@app.put("/activities/{id}", response_model=ApiResponse)
def update_activity(id: int, payload: ActivityCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(ActivityModel).filter(ActivityModel.id == id, ActivityModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target Activity profile not found.", "data": None})
    for k, v in payload.model_dump().items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": "Activity data modifications applied.", "data": ActivityResponse.model_validate(item).model_dump()}

@app.delete("/activities/{id}", response_model=ApiResponse)
def delete_activity(id: int, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(ActivityModel).filter(ActivityModel.id == id, ActivityModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target activity not found.", "data": None})
    item_id = item.id
    db.delete(item)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": "Activity node dropped out of registration successfully.", "data": None}

# --- PROJECTS CRUD ---
@app.get("/projects", response_model=ApiResponse)
def list_projects(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(ProjectModel).filter(ProjectModel.user_id == current_user.id).all()
    return {"success": True, "message": "Project mapping logs returned.", "data": [ProjectResponse.model_validate(i).model_dump() for i in items]}

@app.post("/projects", response_model=ApiResponse)
def create_project(payload: ProjectCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = ProjectModel(user_id=current_user.id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": "Project record saved successfully.", "data": ProjectResponse.model_validate(item).model_dump()}

@app.put("/projects/{id}", response_model=ApiResponse)
def update_project(id: int, payload: ProjectCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(ProjectModel).filter(ProjectModel.id == id, ProjectModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target project entry missing.", "data": None})
    for k, v in payload.model_dump().items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": "Project details modified cleanly.", "data": ProjectResponse.model_validate(item).model_dump()}

@app.delete("/projects/{id}", response_model=ApiResponse)
def delete_project(id: int, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(ProjectModel).filter(ProjectModel.id == id, ProjectModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Project trace missing.", "data": None})
    db.delete(item)
    db.commit()
    invalidate_documents(current_user.id, db, ["Resume", "Applications"])
    return {"success": True, "message": "Project entity clean-purged successfully.", "data": None}

# --- GOALS CRUD ---
@app.get("/goals", response_model=ApiResponse)
def list_goals(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(GoalModel).filter(GoalModel.user_id == current_user.id).all()
    return {"success": True, "message": "Accountability roadmap listed.", "data": [GoalResponse.model_validate(i).model_dump() for i in items]}

@app.post("/goals", response_model=ApiResponse)
def create_goal(payload: GoalCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = GoalModel(user_id=current_user.id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    invalidate_documents(current_user.id, db, ["Essays"])
    return {"success": True, "message": "Target milestones successfully appended.", "data": GoalResponse.model_validate(item).model_dump()}

@app.put("/goals/{id}", response_model=ApiResponse)
def update_goal(id: int, payload: GoalCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(GoalModel).filter(GoalModel.id == id, GoalModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target milestone tracking record missing.", "data": None})
    for k, v in payload.model_dump().items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    invalidate_documents(current_user.id, db, ["Essays"])
    return {"success": True, "message": "Goal data states updated.", "data": GoalResponse.model_validate(item).model_dump()}

@app.delete("/goals/{id}", response_model=ApiResponse)
def delete_goal(id: int, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(GoalModel).filter(GoalModel.id == id, GoalModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Goal history point cannot be located.", "data": None})
    db.delete(item)
    db.commit()
    invalidate_documents(current_user.id, db, ["Essays"])
    return {"success": True, "message": "Goal profile cleanly extracted and dropped.", "data": None}

# --- DOCUMENT MANAGEMENT ENDPOINTS ---
@app.get("/documents", response_model=ApiResponse)
def list_documents(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(DocumentModel).filter(DocumentModel.user_id == current_user.id).all()
    return {"success": True, "message": "Document registry items located.", "data": [DocumentResponse.model_validate(i).model_dump() for i in items]}

@app.post("/documents", response_model=ApiResponse)
def create_document(payload: DocumentCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.type not in ["Resume", "Applications", "Essays"]:
        return JSONResponse(status_code=422, content={"success": False, "message": "Document Generation Engine is exclusively restricted to producing 'Resume', 'Applications', or 'Essays'.", "data": None})
    item = DocumentModel(user_id=current_user.id, status="fresh", version=1, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"success": True, "message": "Document contents recorded properly.", "data": DocumentResponse.model_validate(item).model_dump()}

@app.put("/documents/{id}", response_model=ApiResponse)
def update_document(id: int, payload: DocumentCreate, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.type not in ["Resume", "Applications", "Essays"]:
        return JSONResponse(status_code=422, content={"success": False, "message": "Document target payload violates strict type invariants.", "data": None})
    item = db.query(DocumentModel).filter(DocumentModel.id == id, DocumentModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target text asset details missing.", "data": None})
    for k, v in payload.model_dump().items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    return {"success": True, "message": "Document content successfully updated.", "data": DocumentResponse.model_validate(item).model_dump()}

@app.delete("/documents/{id}", response_model=ApiResponse)
def delete_document(id: int, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(DocumentModel).filter(DocumentModel.id == id, DocumentModel.user_id == current_user.id).first()
    if not item:
        return JSONResponse(status_code=404, content={"success": False, "message": "Target workspace document data asset missing.", "data": None})
    db.delete(item)
    db.commit()
    return {"success": True, "message": "Document storage tracking block dropped.", "data": None}

@app.post("/documents/regenerate", response_model=ApiResponse, summary="Trigger Document Generation Pipeline")
def trigger_engine_regeneration(current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Executes the asynchronous decoupled structured pipeline process against stale modules."""
    uid = current_user.id
    all_engine_types = ["Resume", "Applications", "Essays"]
    
    existing_docs = db.query(DocumentModel).filter(DocumentModel.user_id == uid, DocumentModel.type.in_(all_engine_types)).all()
    existing_types = {d.type for d in existing_docs}
    for target_type in all_engine_types:
        if target_type not in existing_types:
            placeholder = DocumentModel(
                user_id=uid, title=f"My Generated {target_type}", type=target_type,
                content="Pending engine trigger activation execution.", status="stale", version=1, source_hash=""
            )
            db.add(placeholder)
    db.commit()

    stale_documents = db.query(DocumentModel).filter(
        DocumentModel.user_id == uid, DocumentModel.status == "stale", DocumentModel.type.in_(all_engine_types)
    ).all()
    
    if not stale_documents:
        return {
            "success": True,
            "message": "All document registry configurations are fresh.",
            "data": {"updated_documents": [{"type": t, "status": "success"} for t in all_engine_types]}
        }
        
    context = build_generation_context(uid, db)
    updated_documents_log = []
    
    # Decoupled Resume Stage
    resume_doc = db.query(DocumentModel).filter(DocumentModel.user_id == uid, DocumentModel.type == "Resume").first()
    if resume_doc and resume_doc.status == "stale":
        try:
            resume_doc.status = "generating"
            db.commit()
            res_json = generate_resume(context)
            latex_out = render_resume_latex(res_json)
            save_document(uid, "Resume", res_json, latex_out, "latex", db)
            updated_documents_log.append({"type": "Resume", "status": "success"})
        except Exception:
            resume_doc.status = "stale"
            db.commit()
            updated_documents_log.append({"type": "Resume", "status": "failed"})
    else:
        updated_documents_log.append({"type": "Resume", "status": "success"})

    # Decoupled Applications Stage
    app_doc = db.query(DocumentModel).filter(DocumentModel.user_id == uid, DocumentModel.type == "Applications").first()
    if app_doc and app_doc.status == "stale":
        try:
            app_doc.status = "generating"
            db.commit()
            app_json = generate_application(context)
            html_out = render_common_app_html(app_json)
            save_document(uid, "Applications", app_json, html_out, "html", db)
            updated_documents_log.append({"type": "Applications", "status": "success"})
        except Exception:
            app_doc.status = "stale"
            db.commit()
            updated_documents_log.append({"type": "Applications", "status": "failed"})
    else:
        updated_documents_log.append({"type": "Applications", "status": "success"})

    # Decoupled Essays Stage
    essay_doc = db.query(DocumentModel).filter(DocumentModel.user_id == uid, DocumentModel.type == "Essays").first()
    if essay_doc and essay_doc.status == "stale":
        try:
            essay_doc.status = "generating"
            db.commit()
            essay_json = generate_essay(context)
            html_out = render_essay_html(essay_json)
            save_document(uid, "Essays", essay_json, html_out, "html", db)
            updated_documents_log.append({"type": "Essays", "status": "success"})
        except Exception:
            essay_doc.status = "stale"
            db.commit()
            updated_documents_log.append({"type": "Essays", "status": "failed"})
    else:
        updated_documents_log.append({"type": "Essays", "status": "success"})

    return {
        "success": True,
        "message": "Decoupled pipeline run cycle execution finished.",
        "data": {"updated_documents": updated_documents_log}
    }

# --- SEARCH ROUTE ---
@app.get("/search", response_model=ApiResponse)
def global_search(q: str, current_user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = current_user.id
    pattern = f"%{q}%"
    matched_activities = db.query(ActivityModel).filter(ActivityModel.user_id == uid, or_(ActivityModel.title.like(pattern), ActivityModel.description.like(pattern))).all()
    matched_projects = db.query(ProjectModel).filter(ProjectModel.user_id == uid, or_(ProjectModel.title.like(pattern), ProjectModel.description.like(pattern))).all()
    matched_documents = db.query(DocumentModel).filter(DocumentModel.user_id == uid, or_(DocumentModel.title.like(pattern), DocumentModel.content.like(pattern))).all()
    
    return {
        "success": True,
        "message": f"Search matching pattern expressions completed.",
        "data": {
            "activities": [ActivityResponse.model_validate(a).model_dump() for a in matched_activities],
            "projects": [ProjectResponse.model_validate(p).model_dump() for p in matched_projects],
            "documents": [DocumentResponse.model_validate(d).model_dump() for d in matched_documents]
        }
    }

# ==========================================
# 10 GLOBAL ERROR HANDLING OVERRIDES
# ==========================================
@app.exception_handler(RequestValidationError)
def custom_validation_exception_handler(request: Request, exc: RequestValidationError):
    error_details = exc.errors()
    msg = "Data validation error occurred."
    if error_details:
        msg = f"Field validation failure: {error_details[0].get('loc')} - {error_details[0].get('msg')}"
    return JSONResponse(status_code=422, content={"success": False, "message": msg, "data": None})

@app.exception_handler(HTTPException)
def custom_http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"success": False, "message": exc.detail, "data": None})

# ==========================================
# 11 STARTUP LIFECYCLE MANAGEMENT
# ==========================================
@app.on_event("startup")
def on_startup_lifecycle_trigger():
    Base.metadata.create_all(bind=engine)