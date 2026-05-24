import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import crud
from app.db.session import get_db


router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    name: str
    description: str = ""
    owner: str = "Admin User"


@router.get("")
async def list_projects(db: Session = Depends(get_db)):
    projects = crud.list_projects(db)
    if not projects:
        projects = [crud.get_or_create_default_project(db)]
    return [project.to_dict() for project in projects]


@router.post("")
async def create_project(request: ProjectCreate, db: Session = Depends(get_db)):
    project = crud.create_project(db, {
        "id": uuid.uuid4().hex[:12],
        "name": request.name,
        "description": request.description,
        "owner": request.owner,
    })
    db.commit()
    return project.to_dict()


@router.get("/{project_id}/analyses")
async def list_project_analyses(project_id: str, db: Session = Depends(get_db)):
    if not crud.get_project(db, project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return [task.to_dict() for task in crud.list_project_tasks(db, project_id)]


@router.delete("/{project_id}")
async def delete_project(project_id: str, db: Session = Depends(get_db)):
    deleted = crud.delete_project(db, project_id)
    if not deleted:
        raise HTTPException(status_code=400, detail="Project not found or cannot delete default project")
    db.commit()
    return {"project_id": project_id, "deleted": True}
