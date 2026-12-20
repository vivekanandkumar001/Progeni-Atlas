"""
Progeni Atlas — Routes Package
==============================
Authoritative registration of all Flask Blueprints.
"""
from __future__ import annotations

from flask import Flask


def register_blueprints(flask_app: Flask) -> None:
    from app.aptitude.routes import aptitude_bp
    from app.interview.agent_routes import agent_bp
    from app.interview.routes import interview_bp
    from routes.auth_routes import auth_bp
    from routes.mfa_routes import mfa_bp
    from routes.impersonation_routes import impersonation_bp
    from routes.billing_routes import billing_bp
    from routes.candidate_routes import candidate_bp
    from routes.cost_routes import cost_bp
    from routes.public_routes import public_bp
    from routes.recruiter_routes import recruiter_bp
    from routes.super_admin_routes import super_admin_bp
    from routes.system_routes import system_bp

    for bp in (
        system_bp,
        public_bp,
        auth_bp,
        mfa_bp,
        impersonation_bp,
        candidate_bp,
        recruiter_bp,
        billing_bp,
        interview_bp,
        super_admin_bp,
        aptitude_bp,
        cost_bp,
        agent_bp,
    ):
        flask_app.register_blueprint(bp)


__all__ = ["register_blueprints"]
