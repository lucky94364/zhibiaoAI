"""Read model for the two requirement classes and Excel snapshot export."""
from io import BytesIO
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.core import Actor, Key
from app.schemas.requirement_board import (
    BatchReviewRequest,
    BatchReviewResponse,
    RequirementBoard,
    RequirementBoardExportRequest,
)
from app.services.requirement_board import RequirementBoardService
from app.services.requirements import RequirementService


def router(database, settings):
    api = APIRouter()
    board = RequirementBoardService(database, settings)
    requirements = RequirementService(database, settings)

    @api.get('/projects/{project_id}/requirement-board', response_model=RequirementBoard,
             operation_id='project_requirement_board')
    def project_requirement_board(project_id: str):
        """Material catalog rows plus all remaining published requirements."""
        return board.project(project_id)

    @api.post('/projects/{project_id}/requirement-board/export', operation_id='export_requirement_board')
    def export_requirement_board(project_id: str, body: RequirementBoardExportRequest):
        content, filename = board.export(project_id, body)
        return StreamingResponse(
            BytesIO(content),
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={
                'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}",
                'X-Content-Type-Options': 'nosniff',
            },
        )

    @api.post('/projects/{project_id}/reviews/batch', response_model=BatchReviewResponse,
             operation_id='review_requirements_batch')
    def review_requirements_batch(project_id: str, body: BatchReviewRequest, key: Key,
                                  actor: Actor = settings.demo_actor_id):
        return requirements.review_batch(project_id, body, key, actor)

    return api
