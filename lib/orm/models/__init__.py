"""SQLModel table classes for regin.

Every class under this package is imported here so that
`lib.orm.base.metadata` sees them at module-load time — Alembic's
autogenerate relies on that single MetaData collection.
"""

from __future__ import annotations

from lib.orm.models.agent_messages import AgentMessage, RateLimitAlert
from lib.orm.models.agent_runs import AgentRun, AgentRunSession
from lib.orm.models.api_keys import ApiKey
from lib.orm.models.archive import ArchivePackage
from lib.orm.models.comments import Comment, CommentAttachment, CommentThread
from lib.orm.models.defects import Defect, DefectAttachment
from lib.orm.models.features import SessionFeature
from lib.orm.models.grades import SessionGrade
from lib.orm.models.patterns import DocTag, PatternDeployment, PatternDoc, PatternEmbedding, Tag
from lib.orm.models.payload_schema_drift import PayloadSchemaDrift
from lib.orm.models.prompts import PromptTemplate, PromptTemplateBody
from lib.orm.models.proposals import (
    GraphSnapshot,
    ProposalFeedbackComment,
    ProposalFeedbackThread,
    ProposalRevision,
    ProposalRevisionTopic,
    ProposalRun,
    ProposalTopic,
    TopicAudit,
    TopicRefDigest,
)
from lib.orm.models.rules import Experiment, RuleTrigger, RuleTriggerSuppression
from lib.orm.models.stages import ProjectStage
from lib.orm.models.features import Feature, FeatureEvent, FeatureLink, FeatureParticipant
from lib.orm.models.sync import Branch, Repo, Workspace
from lib.orm.models.tasks import AgentTask
from lib.orm.models.trace import (
    BridgeAttachment, PlanSession, PromptImage, Session, SessionRepo,
    SessionSpan, SessionTag, SessionTraceMap, SkillRead, TurnUsage,
)
from lib.orm.models.users import AuditLog, User

__all__ = [
    "AgentMessage",
    "RateLimitAlert",
    "AgentRun",
    "AgentRunSession",
    "AgentTask",
    "ApiKey",
    "ArchivePackage",
    "Comment",
    "CommentAttachment",
    "CommentThread",
    "Defect",
    "DefectAttachment",
    "Feature",
    "FeatureEvent",
    "FeatureLink",
    "FeatureParticipant",
    "SessionFeature",
    "SessionGrade",
    "User", "AuditLog",
    "Repo", "Branch", "Workspace",
    "PatternDoc", "Tag", "DocTag", "PatternDeployment", "PatternEmbedding",
    "PayloadSchemaDrift",
    "ProjectStage",
    "PromptTemplate",
    "PromptTemplateBody",
    "ProposalRun", "ProposalTopic", "ProposalRevision", "ProposalRevisionTopic",
    "ProposalFeedbackThread", "ProposalFeedbackComment",
    "GraphSnapshot", "TopicAudit", "TopicRefDigest",
    "RuleTrigger", "RuleTriggerSuppression", "Experiment",
    "SessionSpan", "Session", "SkillRead", "PlanSession", "TurnUsage",
    "SessionRepo", "SessionTag", "PromptImage", "BridgeAttachment",
    "DiscussionTrace",
]

from lib.orm.models.session_quota import SessionQuota, SessionRetry

from lib.orm.models.workbench import (
    Discussion, DiscussionResult, ExtensionData, WorkbenchExtension, WorkbenchLayout)

from lib.orm.models.workbench import DiscussionTrace
