from fastapi import APIRouter

from . import admin_api, analysis_api, demand_api, network_api, planning_api, session_api

router = APIRouter()
router.include_router(session_api.router)
router.include_router(network_api.router)
router.include_router(demand_api.router)
router.include_router(planning_api.router)
router.include_router(analysis_api.router)
router.include_router(admin_api.router)
