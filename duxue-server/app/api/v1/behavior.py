"""LEGACY / DO NOT EXTEND — 仅维持 App 存量自定义分析配置页兼容。

严禁在此模块新增端点、字段或业务逻辑；新行为观察与报告主路径见 `observation.py`。
"""

from .common import *

router = APIRouter(tags=["behavior-analysis"])

@router.get("/analysis-profiles")
def profiles(principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    rows = db.query(AnalysisProfile).filter(AnalysisProfile.created_by == principal.user_id).all()
    return [{"id": row.id, "name": row.name, "extra_observation_prompt": row.extra_observation_prompt} for row in rows]


@router.get("/analysis-profiles/{profile_id}")
def get_profile(profile_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    row = db.query(AnalysisProfile).filter(AnalysisProfile.id == profile_id, AnalysisProfile.created_by == principal.user_id).one_or_none()
    if row is None: raise HTTPException(404, "analysis profile not found")
    labels = db.query(BehaviorLabelConfig).filter(BehaviorLabelConfig.profile_id == profile_id).order_by(BehaviorLabelConfig.priority.desc()).all()
    return {"id": row.id, "name": row.name, "extra_observation_prompt": row.extra_observation_prompt, "labels": [{"id": label.id, "label_name": label.label_name, "field_prototypes": label.field_prototypes, "priority": label.priority, "is_active": label.is_active} for label in labels]}


@router.post("/analysis-profiles", status_code=201)
def create_profile(body: ProfileCreate, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    row = AnalysisProfile(created_by=principal.user_id, **body.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "name": row.name, "extra_observation_prompt": row.extra_observation_prompt}


@router.patch("/analysis-profiles/{profile_id}")
def patch_profile(profile_id: str, body: ProfilePatch, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    row = db.query(AnalysisProfile).filter(AnalysisProfile.id == profile_id, AnalysisProfile.created_by == principal.user_id).one_or_none()
    if row is None: raise HTTPException(404, "analysis profile not found")
    for key, value in body.model_dump(exclude_unset=True).items(): setattr(row, key, value)
    db.commit()
    return {"id": row.id, "name": row.name, "extra_observation_prompt": row.extra_observation_prompt}


@router.delete("/analysis-profiles/{profile_id}", status_code=204)
def delete_profile(profile_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    row = db.query(AnalysisProfile).filter(AnalysisProfile.id == profile_id, AnalysisProfile.created_by == principal.user_id).one_or_none()
    if row is None: raise HTTPException(404, "analysis profile not found")
    if db.query(Ward).join(GuardianWard, GuardianWard.ward_id == Ward.id).filter(GuardianWard.guardian_id == principal.user_id, Ward.analysis_profile_id == profile_id).count():
        raise HTTPException(409, "profile is assigned to a ward")
    db.delete(row); db.commit()
    return Response(status_code=204)


@router.post("/analysis-profiles/{profile_id}/labels", status_code=201)
def add_label(profile_id: str, body: LabelCreate, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    profile = db.query(AnalysisProfile).filter(AnalysisProfile.id == profile_id, AnalysisProfile.created_by == principal.user_id).one_or_none()
    if profile is None: raise HTTPException(404, "analysis profile not found")
    label = BehaviorLabelConfig(profile_id=profile_id, **body.model_dump())
    db.add(label); db.commit(); db.refresh(label)
    return {"id": label.id, **body.model_dump()}


@router.patch("/analysis-profiles/{profile_id}/labels/{label_id}")
def patch_label(profile_id: str, label_id: str, body: LabelCreate, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    label = db.query(BehaviorLabelConfig).join(AnalysisProfile).filter(BehaviorLabelConfig.id == label_id, BehaviorLabelConfig.profile_id == profile_id, AnalysisProfile.created_by == principal.user_id).one_or_none()
    if label is None: raise HTTPException(404, "behavior label not found")
    for key, value in body.model_dump().items(): setattr(label, key, value)
    db.commit()
    # Classification-only changes can be recomputed from stored fields; mark reports stale meanwhile.
    ward_ids = [row[0] for row in db.query(Ward.id).join(GuardianWard, GuardianWard.ward_id == Ward.id).filter(GuardianWard.guardian_id == principal.user_id, Ward.analysis_profile_id == profile_id).all()]
    if ward_ids:
        db.query(Report).filter(Report.ward_id.in_(ward_ids)).update({Report.profile_changed: True}, synchronize_session=False); db.commit()
    return {"id": label.id, **body.model_dump()}


@router.delete("/analysis-profiles/{profile_id}/labels/{label_id}", status_code=204)
def delete_label(profile_id: str, label_id: str, principal: Principal = Depends(current_guardian), db: Session = Depends(get_db)):
    label = db.query(BehaviorLabelConfig).join(AnalysisProfile).filter(BehaviorLabelConfig.id == label_id, BehaviorLabelConfig.profile_id == profile_id, AnalysisProfile.created_by == principal.user_id).one_or_none()
    if label is None: raise HTTPException(404, "behavior label not found")
    db.delete(label); db.commit(); return Response(status_code=204)
