"""Webpage and Account endpoints: /api/webpages, /api/accounts."""

from fastapi import APIRouter

from hominy.main.api import Resource, make_router
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.webpage import schemas
from hominy.webpage.models import Account, Webpage

router = APIRouter()
router.include_router(
    make_router(Resource(Webpage, "webpages", schemas.WebpageIn, schemas.WebpageRead))
)
router.include_router(
    make_router(
        Resource(
            Account,
            "accounts",
            schemas.AccountIn,
            schemas.AccountRead,
            refs={
                "person_uuid": ("person", Person),
                "organization_uuid": ("organization", Organization),
                "webpage_uuid": ("webpage", Webpage),
            },
        )
    )
)
