import os
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pymongo.errors import PyMongoError
from app.services.scheduler import tick

app = FastAPI()


@app.get('/api/scheduler')
async def scheduled_tick(request: Request):
    secret = os.getenv('CRON_SECRET')
    if not secret:
        return JSONResponse({'detail': 'Scheduler is not configured'}, status_code=503)
    supplied = request.headers.get('authorization', '')
    if supplied != f'Bearer {secret}':
        return JSONResponse({'detail': 'Unauthorized'}, status_code=401)
    try:
        await run_in_threadpool(tick)
    except PyMongoError:
        return JSONResponse({'detail': 'Scheduler database operation failed'}, status_code=503)
    return {'ok': True}
