from fastapi import APIRouter

from .access_codes import router as access_codes_router
from .access_logs import router as access_logs_router
from .apartments import router as apartments_router
from .chatgpt_guest import router as chatgpt_guest_router
from .chatgpt_guest_auth import router as chatgpt_guest_auth_router
from .commands import router as commands_router
from .device_agent import router as device_agent_router
from .devices import router as devices_router
from .firmware import router as firmware_router
from .guest import router as guest_router
from .manager import router as manager_router
from .monitor import router as monitor_router
from .uptime import router as uptime_router
from .wifi_scans import router as wifi_scans_router

router = APIRouter()
router.include_router(monitor_router)
router.include_router(uptime_router)
router.include_router(firmware_router)
router.include_router(wifi_scans_router)
router.include_router(apartments_router)
router.include_router(devices_router)
router.include_router(access_codes_router)
router.include_router(commands_router)
router.include_router(access_logs_router)
router.include_router(guest_router)
router.include_router(manager_router)
router.include_router(chatgpt_guest_auth_router)
router.include_router(chatgpt_guest_router)
router.include_router(device_agent_router)
