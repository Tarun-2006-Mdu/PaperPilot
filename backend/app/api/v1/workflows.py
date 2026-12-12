from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.logging import get_logger
from app.database.database import get_db
from app.database.models import User, WorkflowExecution
from app.schemas.rag import (
    WorkflowApprovalRequest,
    WorkflowStartRequest,
    WorkflowStatusResponse,
)
from app.services.report_service import ReportService
from app.workflows.nodes.pipeline_nodes import final_response_node, report_generation_node
from app.workflows.research_graph import build_research_graph

router = APIRouter(prefix="/workflows", tags=["LangGraph Workflows"])
logger = get_logger(__name__)


def _serialize_state(state: dict[str, Any]) -> dict[str, Any]:
    # Strip raw embedding vectors before storing in PostgreSQL JSON snapshot
    clean = dict(state)
    if "embeddings" in clean:
        clean["embeddings_count"] = len(clean.get("embeddings") or [])
        clean.pop("embeddings", None)
    if "extracted_text" in clean and isinstance(clean["extracted_text"], str):
        clean["extracted_text_preview"] = clean["extracted_text"][:1000]
        clean.pop("extracted_text", None)
    return clean


def _to_response(wf: WorkflowExecution) -> WorkflowStatusResponse:
    return WorkflowStatusResponse(
        id=wf.id,
        workflow_name=wf.workflow_name,
        status=wf.status,
        current_node=wf.current_node,
        completed_nodes=wf.completed_nodes or [],
        awaiting_approval=wf.awaiting_approval,
        approved=wf.approved,
        error_message=wf.error_message,
        state_snapshot=wf.state_snapshot or {},
        started_at=wf.started_at,
        completed_at=wf.completed_at,
    )


@router.post("/run", response_model=WorkflowStatusResponse, status_code=status.HTTP_201_CREATED)
async def run_research_workflow(
    payload: WorkflowStartRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowStatusResponse:
    started = time.monotonic()
    wf = WorkflowExecution(
        user_id=current_user.id,
        workflow_name="research_pipeline",
        status="running",
    )
    db.add(wf)
    await db.commit()
    await db.refresh(wf)

    compiled = build_research_graph(interrupt_before_report=not payload.auto_approve_report)
    config: dict[str, Any] = {"configurable": {"thread_id": wf.id}}
    initial_state = {
        "workflow_id": wf.id,
        "user_id": current_user.id,
        "query": payload.query,
        "providers": payload.providers or ["openalex", "arxiv"],
        "max_papers": payload.max_papers,
        "auto_approve_report": payload.auto_approve_report,
        "approved": True if payload.auto_approve_report else None,
        "completed_nodes": [],
        "errors": [],
    }

    try:
        result_state = await compiled.ainvoke(initial_state, config=config)
        awaiting = (
            not payload.auto_approve_report
            and "citation_validation" in (result_state.get("completed_nodes") or [])
            and "final_response" not in (result_state.get("completed_nodes") or [])
        )
        if not awaiting and payload.auto_approve_report and result_state.get("selected_paper"):
            report = await ReportService().generate_workflow_pdf_report(
                db, current_user, workflow_id=wf.id, state=result_state
            )
            result_state["report_id"] = report.id
            result_state["report_title"] = report.title

        wf.current_node = result_state.get("current_node")
        wf.completed_nodes = result_state.get("completed_nodes") or []
        wf.awaiting_approval = awaiting
        wf.status = "awaiting_approval" if awaiting else "completed"
        wf.state_snapshot = _serialize_state(result_state)
        if not awaiting:
            wf.completed_at = datetime.now(timezone.utc)
    except Exception as exc:
        wf.status = "failed"
        wf.error_message = str(exc)
        wf.completed_at = datetime.now(timezone.utc)
        logger.error("workflow_run_failed", workflow_id=wf.id, error=str(exc))

    await db.commit()
    await db.refresh(wf)
    logger.info(
        "workflow_run_finished",
        workflow_id=wf.id,
        status=wf.status,
        awaiting_approval=wf.awaiting_approval,
        duration_ms=round((time.monotonic() - started) * 1000, 2),
    )
    return _to_response(wf)


@router.post("/{workflow_id}/approve", response_model=WorkflowStatusResponse)
async def approve_workflow_report(
    workflow_id: str,
    payload: WorkflowApprovalRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowStatusResponse:
    started = time.monotonic()
    wf = (
        await db.execute(
            select(WorkflowExecution).where(
                WorkflowExecution.id == workflow_id,
                WorkflowExecution.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found.")

    # Guard against duplicate report generation on repeated approval clicks
    if wf.status == "completed" and (wf.state_snapshot or {}).get("report_id"):
        return _to_response(wf)
    if wf.status == "rejected" and not payload.approved:
        return _to_response(wf)

    saved_state: dict[str, Any] = dict(wf.state_snapshot or {})

    if not payload.approved:
        wf.approved = False
        wf.awaiting_approval = False
        wf.status = "rejected"
        saved_state["approved"] = False
        wf.state_snapshot = _serialize_state(saved_state)
        wf.completed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(wf)
        logger.info("workflow_rejected", workflow_id=wf.id)
        return _to_response(wf)

    wf.approved = True
    wf.awaiting_approval = False
    wf.status = "generating_report"
    await db.commit()

    compiled = build_research_graph(interrupt_before_report=True)
    config: dict[str, Any] = {"configurable": {"thread_id": wf.id}}

    try:
        snapshot = compiled.get_state(config)
        if snapshot and snapshot.values:
            await compiled.aupdate_state(config, {"approved": True})
            resumed_state = await compiled.ainvoke(None, config=config)
        else:
            # Fallback state restoration if server restarted since checkpoint
            restored = {
                **saved_state,
                "workflow_id": wf.id,
                "user_id": current_user.id,
                "approved": True,
                "auto_approve_report": True,
                "completed_nodes": list(wf.completed_nodes or []),
            }
            rg_update = await report_generation_node(restored)  # type: ignore[arg-type]
            restored.update(rg_update)
            fr_update = await final_response_node(restored)  # type: ignore[arg-type]
            restored.update(fr_update)
            resumed_state = restored

        report = await ReportService().generate_workflow_pdf_report(
            db,
            current_user,
            workflow_id=wf.id,
            state=resumed_state,
        )
        if not report.id or not Path(report.file_path).exists():
            raise RuntimeError("Generated PDF report file could not be verified on disk.")

        resumed_state["report_id"] = report.id
        resumed_state["report_title"] = report.title
        if isinstance(resumed_state.get("final_output"), dict):
            resumed_state["final_output"]["report_id"] = report.id
            resumed_state["final_output"]["report_title"] = report.title

        wf.status = "completed"
        wf.current_node = resumed_state.get("current_node") or "final_response"
        wf.completed_nodes = resumed_state.get("completed_nodes") or list(wf.completed_nodes or [])
        wf.state_snapshot = _serialize_state(resumed_state)
        wf.completed_at = datetime.now(timezone.utc)
        logger.info(
            "workflow_approved_and_completed",
            workflow_id=wf.id,
            report_id=report.id,
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
    except Exception as exc:
        wf.status = "failed"
        wf.error_message = f"Report generation failed after approval: {exc}"
        wf.completed_at = datetime.now(timezone.utc)
        logger.error("workflow_approval_resume_failed", workflow_id=wf.id, error=str(exc))

    await db.commit()
    await db.refresh(wf)
    return _to_response(wf)


@router.get("/{workflow_id}", response_model=WorkflowStatusResponse)
async def get_workflow(
    workflow_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowStatusResponse:
    wf = (
        await db.execute(
            select(WorkflowExecution).where(
                WorkflowExecution.id == workflow_id,
                WorkflowExecution.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found.")
    return _to_response(wf)


@router.get("/{workflow_id}/status")
async def get_workflow_status(
    workflow_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    wf = await get_workflow(workflow_id, current_user, db)
    return {
        "id": wf.id,
        "status": wf.status,
        "current_node": wf.current_node,
        "completed_nodes": wf.completed_nodes,
        "awaiting_approval": wf.awaiting_approval,
        "approved": wf.approved,
        "error_message": wf.error_message,
        "state_snapshot": wf.state_snapshot,
    }
