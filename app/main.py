from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1.leave import router as leave_router
from app.core.config import get_settings

app = FastAPI(title='Zemicon Workspace API')
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().frontend_origin], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
app.include_router(leave_router, prefix='/api/v1')


@app.get('/health')
def health():
    return {'status': 'ok'}
