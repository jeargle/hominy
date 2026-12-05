"""Web routes for Webpage, Platform and Account."""

from fastapi import APIRouter

from hominy.main.web import crud_router
from hominy.webpage import api, schemas

router = APIRouter()
router.include_router(
    crud_router(
        "webpages",
        schemas.WebpageIn,
        schemas.WebpageRead,
        create=api.create_webpage,
        request_one=api.request_webpage,
        request_many=api.request_webpages,
        update=api.update_webpage,
        delete=api.delete_webpage,
    )
)
router.include_router(
    crud_router(
        "platforms",
        schemas.PlatformIn,
        schemas.PlatformRead,
        create=api.create_platform,
        request_one=api.request_platform,
        request_many=api.request_platforms,
        update=api.update_platform,
        delete=api.delete_platform,
    )
)
router.include_router(
    crud_router(
        "accounts",
        schemas.AccountIn,
        schemas.AccountRead,
        create=api.create_account,
        request_one=api.request_account,
        request_many=api.request_accounts,
        update=api.update_account,
        delete=api.delete_account,
    )
)
