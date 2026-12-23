"""Export all ORM models so Alembic autogenerate discovers every table."""
from app.models.conversation import Conversation, Message
from app.models.execution import ApprovalRequest, ExecutionRecord, Notification
from app.models.integration import ConnectedIntegration, OAuthCredential, OAuthSession
from app.models.task import Task
from app.models.user import User
from app.models.workflow import Workflow, WorkflowSchedule, WorkflowStep

__all__ = [
    "User",
    "Conversation",
    "Message",
    "ConnectedIntegration",
    "OAuthCredential",
    "OAuthSession",
    "Workflow",
    "WorkflowStep",
    "WorkflowSchedule",
    "Task",
    "ExecutionRecord",
    "ApprovalRequest",
    "Notification",
]
