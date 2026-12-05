"""Web routes for Organization."""

from fastapi import APIRouter

from hominy.main.web import crud_router
from hominy.organization import api, schemas

router = APIRouter()
router.include_router(
    crud_router(
        "organizations",
        schemas.OrganizationIn,
        schemas.OrganizationRead,
        create=api.create_organization,
        request_one=api.request_organization,
        request_many=api.request_organizations,
        update=api.update_organization,
        delete=api.delete_organization,
    )
)
