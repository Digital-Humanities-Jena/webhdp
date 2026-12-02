"""Account and revocation checks shared by bearer sessions and bounded download grants."""

from database.database import db
from database.models import TokenBlocklist, User
from services.model_publication_accounts import demo_sign_in_allowed, is_demo


def token_revoked(jwt_payload):
    jti = jwt_payload["jti"]
    token = db.session.query(TokenBlocklist.id).filter_by(jti=jti).scalar()
    if token is not None:
        return True

    identity = jwt_payload.get("sub")
    try:
        user_id = int(identity)
    except (TypeError, ValueError):
        return True

    user = db.session.get(User, user_id)
    if not user or not user.is_verified:
        return True

    if is_demo(user) and not demo_sign_in_allowed(user):
        return True

    token_version = int(jwt_payload.get("token_version", 0) or 0)
    return token_version != int(user.token_version or 0)
