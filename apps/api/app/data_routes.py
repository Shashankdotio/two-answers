from fastapi import APIRouter

from app.data_models import DataProfileRequest, DataProfileResponse
from app.data_profile import profile_data

router = APIRouter(prefix="/api/v1/data")


@router.post("/profile", response_model=DataProfileResponse)
def profile(request: DataProfileRequest) -> DataProfileResponse:
    return profile_data(request)
