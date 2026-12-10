from flask_login import current_user

from ..extensions import db
from ..models import AuditLog


def audit(action, target=None, detail=None, actor=None):
    if actor is None and current_user and getattr(current_user, "is_authenticated", False):
        actor = current_user
    db.session.add(
        AuditLog(
            actor_id=actor.id if actor else None,
            action=action,
            target=target,
            detail=(detail or "")[:500] or None,
        )
    )
