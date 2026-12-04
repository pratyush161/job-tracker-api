from fastapi import APIRouter

from app.api.routes import applications, auth, dashboard, interviews, notifications, reminders

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(applications.router)
api_router.include_router(interviews.router)
api_router.include_router(reminders.router)
api_router.include_router(notifications.router)
api_router.include_router(dashboard.router)
