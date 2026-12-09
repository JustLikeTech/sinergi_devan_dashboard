from fastapi import APIRouter

router = APIRouter(
    prefix="/api/notifications",
    tags=["Notifications"]
)


@router.get("/")
def get_notifications():
    return {"message": "Notifications endpoint"}
