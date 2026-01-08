from fastapi import FastAPI, APIRouter, HTTPException, UploadFile, File, Form, Depends, Header
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional
import uuid
from datetime import datetime, timezone, timedelta
import jwt
import base64

# -------------------- LOGGING --------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Ensure .env is loaded
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# -------------------- ENV VALIDATION --------------------
REQUIRED_ENV_VARS = ["MONGO_URL", "DB_NAME", "ADMIN_EMAIL", "ADMIN_PASSWORD", "JWT_SECRET"]
missing = [v for v in REQUIRED_ENV_VARS if not os.environ.get(v)]

if missing:
    raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]

ADMIN_EMAIL = os.environ["ADMIN_EMAIL"].strip().strip('"').strip("'")
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"].strip().strip('"').strip("'")
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALGORITHM = "HS256"

logger.info("Environment variables loaded successfully")
logger.info(f"ADMIN_EMAIL: {repr(ADMIN_EMAIL)}")
logger.info(f"MongoDB Database: {DB_NAME}")

# -------------------- DATABASE --------------------
client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

# -------------------- APP --------------------
app = FastAPI()

# ✅ FIXED CORS - Correct origins for production and development
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://rexora.vercel.app",
        "http://localhost:3000"
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

api_router = APIRouter(prefix="/api")

# -------------------- MODELS --------------------
class AdminLogin(BaseModel):
    email: str
    password: str

class Project(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str
    description: str = ""
    video_data: str
    thumbnail: str = ""
    category: str = "Project"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ProjectCreate(BaseModel):
    title: str
    description: str = ""
    category: str = "Project"

class ProjectUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None

class ProjectResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    title: str
    description: str
    thumbnail: str
    category: str
    created_at: str

class Service(BaseModel):
    icon: str
    title: str
    description: str

class SiteSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default="site_settings")
    logo: str = ""
    hero_title: str = "Rexora Media"
    hero_tagline: str = "Visuals built to perform"
    about_title: str = "About Us"
    about_text_1: str = ""
    about_text_2: str = ""
    services: List[Service] = []
    stats: List[dict] = []
    instagram_url: str = "https://instagram.com/rexoramedia"
    contact_email: str = "rexoramedia@gmail.com"

class SiteSettingsUpdate(BaseModel):
    logo: Optional[str] = None
    hero_title: Optional[str] = None
    hero_tagline: Optional[str] = None
    about_title: Optional[str] = None
    about_text_1: Optional[str] = None
    about_text_2: Optional[str] = None
    services: Optional[List[Service]] = None
    stats: Optional[List[dict]] = None
    instagram_url: Optional[str] = None
    contact_email: Optional[str] = None

class Review(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_name: str
    review_text: str
    star_rating: int = Field(ge=1, le=5)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ReviewCreate(BaseModel):
    client_name: str
    review_text: str
    star_rating: int = Field(ge=1, le=5)

class ReviewUpdate(BaseModel):
    client_name: Optional[str] = None
    review_text: Optional[str] = None
    star_rating: Optional[int] = Field(None, ge=1, le=5)

class ReviewResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    client_name: str
    review_text: str
    star_rating: int
    created_at: str

# -------------------- AUTH --------------------
def create_token(email: str) -> str:
    payload = {
        "email": email,
        "exp": datetime.now(timezone.utc) + timedelta(hours=24)
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def verify_token(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header")

    token = authorization.split(" ")[1]
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

@api_router.post("/admin/login")
async def admin_login(login: AdminLogin):
    """Admin login endpoint with immediate response"""
    email = login.email.strip()
    password = login.password.strip()

    logger.info(f"Login attempt for: {email}")

    if email.lower() != ADMIN_EMAIL.lower():
        logger.warning(f"Invalid email: {email}")
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if password != ADMIN_PASSWORD:
        logger.warning("Invalid password")
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_token(email)
    logger.info(f"Login successful for: {email}")
    return {"token": token, "message": "Login successful"}

@api_router.get("/admin/verify")
async def verify_admin(payload: dict = Depends(verify_token)):
    return {"valid": True, "email": payload["email"]}

# ✅ NEW: Admin stats endpoint
@api_router.get("/admin/stats")
async def get_admin_stats(payload: dict = Depends(verify_token)):
    """Get dashboard statistics"""
    total_projects = await db.projects.count_documents({})
    
    # Get site settings to count active services
    settings = await db.site_settings.find_one({"id": "site_settings"})
    active_services = len(settings.get("services", [])) if settings else 0
    
    # Count projects from last 7 days
    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)
    recent_projects = await db.projects.count_documents({
        "created_at": {"$gte": seven_days_ago.isoformat()}
    })
    
    return {
        "total_projects": total_projects,
        "active_services": active_services,
        "recent_projects": recent_projects
    }

# -------------------- PROJECTS --------------------
@api_router.post("/projects", response_model=ProjectResponse)
async def create_project(
    title: str = Form(...),
    description: str = Form(""),
    category: str = Form("Project"),
    video: UploadFile = File(...),
    thumbnail: UploadFile = File(None),
    payload: dict = Depends(verify_token)
):
    """Create new project with video and optional thumbnail"""
    video_content = await video.read()
    if len(video_content) / (1024 * 1024) > 10:
        raise HTTPException(status_code=400, detail="Video too large (max 10MB)")

    video_base64 = base64.b64encode(video_content).decode()

    thumbnail_base64 = ""
    if thumbnail:
        thumb = await thumbnail.read()
        thumbnail_base64 = f"data:{thumbnail.content_type};base64,{base64.b64encode(thumb).decode()}"

    project = {
        "id": str(uuid.uuid4()),
        "title": title,
        "description": description,
        "video_data": video_base64,
        "thumbnail": thumbnail_base64,
        "category": category,
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    await db.projects.insert_one(project)
    logger.info(f"Project created: {project['id']}")

    return ProjectResponse(**project)

@api_router.get("/projects", response_model=List[ProjectResponse])
async def get_projects():
    """Get all projects (without video data for performance)"""
    projects = await db.projects.find({}, {"_id": 0, "video_data": 0}).to_list(1000)
    return projects

@api_router.get("/projects/{project_id}")
async def get_project_video(project_id: str):
    """Get specific project with video data"""
    project = await db.projects.find_one({"id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"video_data": project["video_data"]}

# ✅ NEW: Update project endpoint
@api_router.put("/projects/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str,
    update: ProjectUpdate,
    payload: dict = Depends(verify_token)
):
    """Update project metadata (title, description, category)"""
    project = await db.projects.find_one({"id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    update_data = {k: v for k, v in update.model_dump().items() if v is not None}
    
    if update_data:
        await db.projects.update_one({"id": project_id}, {"$set": update_data})
        logger.info(f"Project updated: {project_id}")
    
    # Fetch updated project
    updated_project = await db.projects.find_one({"id": project_id}, {"_id": 0, "video_data": 0})
    return ProjectResponse(**updated_project)

# ✅ NEW: Delete project endpoint
@api_router.delete("/projects/{project_id}")
async def delete_project(project_id: str, payload: dict = Depends(verify_token)):
    """Delete a project"""
    result = await db.projects.delete_one({"id": project_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    
    logger.info(f"Project deleted: {project_id}")
    return {"message": "Project deleted successfully"}

# -------------------- REVIEWS --------------------
@api_router.post("/reviews", response_model=ReviewResponse)
async def create_review(review: ReviewCreate, payload: dict = Depends(verify_token)):
    """Create new client review"""
    data = {
        "id": str(uuid.uuid4()),
        **review.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.reviews.insert_one(data)
    logger.info(f"Review created: {data['id']}")
    return data

@api_router.get("/reviews", response_model=List[ReviewResponse])
async def get_reviews():
    """Get all reviews"""
    return await db.reviews.find({}, {"_id": 0}).to_list(1000)

# ✅ NEW: Update review endpoint
@api_router.put("/reviews/{review_id}", response_model=ReviewResponse)
async def update_review(
    review_id: str,
    update: ReviewUpdate,
    payload: dict = Depends(verify_token)
):
    """Update a review"""
    review = await db.reviews.find_one({"id": review_id}, {"_id": 0})
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    
    update_data = {k: v for k, v in update.model_dump().items() if v is not None}
    
    if update_data:
        await db.reviews.update_one({"id": review_id}, {"$set": update_data})
        logger.info(f"Review updated: {review_id}")
    
    # Fetch updated review
    updated_review = await db.reviews.find_one({"id": review_id}, {"_id": 0})
    return ReviewResponse(**updated_review)

# ✅ NEW: Delete review endpoint
@api_router.delete("/reviews/{review_id}")
async def delete_review(review_id: str, payload: dict = Depends(verify_token)):
    """Delete a review"""
    result = await db.reviews.delete_one({"id": review_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Review not found")
    
    logger.info(f"Review deleted: {review_id}")
    return {"message": "Review deleted successfully"}

# -------------------- SITE SETTINGS --------------------
@api_router.get("/site-settings")
async def get_site_settings():
    """Get site settings"""
    settings = await db.site_settings.find_one({"id": "site_settings"}, {"_id": 0})
    return settings or SiteSettings().model_dump()

@api_router.put("/site-settings")
async def update_site_settings(
    settings: SiteSettingsUpdate,
    payload: dict = Depends(verify_token)
):
    """Update site settings"""
    data = {k: v for k, v in settings.model_dump().items() if v is not None}
    await db.site_settings.update_one({"id": "site_settings"}, {"$set": data}, upsert=True)
    logger.info("Site settings updated")
    return {"message": "Site settings updated"}

# ✅ NEW: Logo upload endpoint
@api_router.post("/site-settings/logo")
async def upload_logo(
    logo: UploadFile = File(...),
    payload: dict = Depends(verify_token)
):
    """Upload site logo"""
    if not logo.content_type.startswith('image/'):
        raise HTTPException(status_code=400, detail="File must be an image")
    
    logo_content = await logo.read()
    if len(logo_content) / (1024 * 1024) > 2:
        raise HTTPException(status_code=400, detail="Logo too large (max 2MB)")
    
    logo_base64 = f"data:{logo.content_type};base64,{base64.b64encode(logo_content).decode()}"
    
    await db.site_settings.update_one(
        {"id": "site_settings"},
        {"$set": {"logo": logo_base64}},
        upsert=True
    )
    
    logger.info("Logo uploaded successfully")
    return {"logo": logo_base64}

# -------------------- HEALTH --------------------
@app.get("/")
async def root():
    return {"message": "Rexora Media API running"}

@app.get("/health")
async def health():
    return {"status": "healthy"}

app.include_router(api_router)

@app.on_event("shutdown")
async def shutdown():
    client.close()
