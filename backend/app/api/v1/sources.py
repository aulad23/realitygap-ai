"""Adding sources (URLs or PDF uploads) to an investigation."""

from typing import Annotated

from fastapi import APIRouter, File, UploadFile, status

from app import schemas
from app.api.v1.deps import IdempotencyKeyDep, SessionDep, WriterDep
from app.services import source_service

router = APIRouter(prefix="/investigations", tags=["sources"])


@router.post(
    "/{investigation_id}/sources",
    status_code=status.HTTP_201_CREATED,
    response_model=schemas.ItemList[schemas.Source],
)
def add_url_sources(
    investigation_id: str,
    body: schemas.SourceUrlsCreate,
    session: SessionDep,
    ctx: WriterDep,
    idempotency_key: IdempotencyKeyDep = None,
) -> schemas.ItemList[schemas.Source]:
    items = source_service.add_urls(
        session, ctx, investigation_id, body.urls, idempotency_key=idempotency_key
    )
    return schemas.ItemList[schemas.Source](items=items)


@router.post(
    "/{investigation_id}/files",
    status_code=status.HTTP_201_CREATED,
    response_model=schemas.ItemList[schemas.Source],
)
def upload_pdf_sources(
    investigation_id: str,
    files: Annotated[list[UploadFile], File(description="One or more PDF files")],
    session: SessionDep,
    ctx: WriterDep,
    idempotency_key: IdempotencyKeyDep = None,
) -> schemas.ItemList[schemas.Source]:
    incoming = [
        source_service.IncomingFile(filename=f.filename, content_type=f.content_type, stream=f.file)
        for f in files
    ]
    items = source_service.add_pdfs(
        session, ctx, investigation_id, incoming, idempotency_key=idempotency_key
    )
    return schemas.ItemList[schemas.Source](items=items)
