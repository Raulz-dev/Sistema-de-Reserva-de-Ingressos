from fastapi import APIRouter, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.cinemas.presentation.router import router as cinemas_router
from app.config.settings import settings
from app.movies.presentation.router import router as movies_router
from app.reservations.presentation.router import router as reservations_router
from app.sessions.presentation.router import router as sessions_router
from app.users.presentation.auth_router import router as auth_router
from app.users.presentation.recovery_router import router as recovery_router
from app.users.presentation.router import router as users_router

app = FastAPI(title=settings.app_name, debug=settings.debug)
api_v1 = APIRouter(prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def handle_request_validation_error(
    _request: Request, error: RequestValidationError
) -> JSONResponse:
    # Validation errors can contain the submitted value or the entire payload.
    details = [
        {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": details},
    )


@app.get("/health", tags=["Health"])
def read_health():

    return {
        "status": "healthy",
        "environment": settings.app_env,
    }


api_v1.include_router(users_router)
api_v1.include_router(auth_router)
api_v1.include_router(recovery_router)
api_v1.include_router(movies_router)
api_v1.include_router(cinemas_router)
api_v1.include_router(sessions_router)
api_v1.include_router(reservations_router)


app.include_router(api_v1)
