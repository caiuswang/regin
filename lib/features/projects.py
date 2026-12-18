"""Explicit project membership, independent of a feature's owning project."""

from sqlalchemy import delete, text
from sqlmodel import Session, select

from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models import Feature, FeatureParticipant, Repo

log = get_activity_logger("features")


def _feature(session: Session, feature_id: int) -> Feature:
    feature = session.get(Feature, feature_id)
    if feature is None:
        raise ValueError(f"no feature {feature_id}")
    return feature


def _membership(feature: Feature, extra: set[int]) -> dict:
    participants = extra | {feature.project_id} if feature.project_id is not None else extra
    return {"feature_id": feature.id, "project_id": feature.project_id,
            "participant_ids": sorted(participants)}


def get_projects(feature_id: int) -> dict:
    with SessionLocal() as session:
        feature = _feature(session, feature_id)
        extra = set(session.exec(select(FeatureParticipant.repo_id).where(
            FeatureParticipant.feature_id == feature_id)).all())
        return _membership(feature, extra)


def set_projects(feature_id: int, repo_ids: set[int]) -> dict:
    with SessionLocal() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        feature = _feature(session, feature_id)
        known = set(session.exec(select(Repo.id).where(Repo.id.in_(repo_ids))).all())
        if unknown := repo_ids - known:
            raise ValueError(f"unknown project(s): {', '.join(map(str, sorted(unknown)))}")
        extra = repo_ids - {feature.project_id}
        session.execute(delete(FeatureParticipant).where(
            FeatureParticipant.feature_id == feature_id))
        session.add_all(FeatureParticipant(feature_id=feature_id, repo_id=repo_id)
                        for repo_id in extra)
        session.commit()
        result = _membership(feature, extra)
    log.write("feature_projects_set", feature_id=feature_id, repo_ids=sorted(extra))
    return result


def features_for_project(project_id: int) -> list[tuple[int, str]]:
    with SessionLocal() as session:
        extra = select(FeatureParticipant.feature_id).where(
            FeatureParticipant.repo_id == project_id)
        return list(session.exec(select(Feature.id, Feature.title).where(
            (Feature.project_id == project_id) | Feature.id.in_(extra)
        ).order_by(Feature.id)).all())
