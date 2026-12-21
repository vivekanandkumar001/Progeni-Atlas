"""
Progeni Atlas — Authentication Blueprint
=========================================
Enterprise auth routes: email check, register, verify-otp, resend-otp,
login, logout, refresh, forgot-password, reset-password.
"""

from core.http_utils import safe_log_tag
import hashlib
import os
import secrets
import uuid
import datetime
from datetime import datetime, timezone, timedelta
import traceback
import jwt
import httpx
from flask import Blueprint, request, jsonify, make_response, g

from core.db import get_mongo_db
from core.wallet import grant_signup_free_credits
from core.simple_limiter import allow as _rate_allow, client_ip as _client_ip
from core.security import (
    hash_password, verify_password, validate_password_strength,
    hash_otp, check_otp_hash, generate_otp_code,
    send_otp_email_smtp, _as_aware_utc, link_candidate_records_by_email,
    _decode_access_token, _authenticate_request, resolve_user, require_auth,
    revoke_token, is_token_revoked,
    SWAMI_SECRET_KEY, JWT_ALGORITHM, OTP_TTL_SEC,
    OTP_RESEND_COOLDOWN_SEC, OTP_MAX_ATTEMPTS, OTP_RE
)

ORG_DASHBOARD_ROLES = ("recruiter", "admin", "org_admin", "hr")


def _dashboard_for_role(role: str) -> str:
    r = str(role or "candidate").lower().strip()
    if r == "super_admin":
        return "/super-admin"
    if r in ORG_DASHBOARD_ROLES:
        return "/recruiter/dashboard"
    return "/candidate/dashboard"


def _issue_refresh_token(db, user_id: str) -> str | None:
    if db is None or not user_id:
        return None
    raw = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    now_utc = datetime.now(timezone.utc)
    expires_at = now_utc + timedelta(days=14)
    try:
        db.refresh_tokens.insert_one({
            "token_hash": token_hash,
            "user_id": user_id,
            "expires_at": expires_at,
            "created_at": now_utc,
        })
        return raw
    except Exception:
        return None


def _encode_access_jwt(user_id: str, email: str, role: str, org_id: str | None, token_version: int = 1) -> str:
    exp_timestamp = int(datetime.now(timezone.utc).timestamp()) + 7 * 24 * 3600
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "exp": exp_timestamp,
        "ver": max(1, int(token_version or 1)),
        "org_id": str(org_id) if org_id else None,
    }
    token = jwt.encode(payload, SWAMI_SECRET_KEY, algorithm="HS256")
    return token.decode("utf-8") if isinstance(token, bytes) else token


def _set_auth_cookies(resp, access_token: str, role: str, refresh_token: str | None = None) -> None:
    is_prod = os.environ.get("APP_ENV", "development").strip().lower() in ("production", "prod")
    resp.set_cookie("tp_session", access_token, max_age=7*24*3600, path="/", samesite="Lax", httponly=True, secure=is_prod)
    resp.set_cookie("tp_role", role, max_age=7*24*3600, path="/", samesite="Lax", httponly=True, secure=is_prod)
    if refresh_token:
        resp.set_cookie("tp_refresh", refresh_token, max_age=14*24*3600, path="/", samesite="Lax", httponly=True, secure=is_prod)

auth_bp = Blueprint("auth_bp", __name__)

@auth_bp.route("/api/auth/check-email", methods=["POST"])
def check_email_exists():
    """Duplicate Account Guard: Check if email already exists in MongoDB."""
    try:
        if not _rate_allow(f"check-email:{_client_ip(request)}", 10, 60):
            return jsonify({"error": "Too many requests. Please try again later."}), 429

        data = request.get_json(silent=True, force=True) or {}
        email = data.get("email", "").strip().lower()
        if not email:
            return jsonify({"exists": False}), 400

        db = get_mongo_db()
        user = db.users.find_one({"email": email})
        if user:
            return jsonify({
                "exists": True,
                "isVerified": user.get("is_email_verified", False),
                "role": user.get("role", "candidate"),
                "message": "Account already exists with this email address."
            }), 200

        return jsonify({"exists": False}), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@auth_bp.route("/api/auth/register", methods=["POST"])
def register():
    """User Registration with Duplicate Guard & 2-Minute Email OTP generation via MongoDB."""
    try:
        if not _rate_allow(f"register:{_client_ip(request)}", 10, 300):
            return jsonify({"error": "Too many requests. Please try again later."}), 429
        from core.feature_flags import is_enabled

        if not is_enabled("new_registrations"):
            return jsonify({"error": "New registrations are temporarily paused. Please try again later."}), 403
        data = request.get_json(silent=True, force=True) or {}
        email = data.get("email", "").strip().lower()
        password = data.get("password", "")
        full_name = data.get("fullName", "").strip()
        requested_role = data.get("role", "candidate").strip().lower()
        # Security Guard: Only candidate and recruiter roles can be publicly registered.
        # Administrative roles (admin, super_admin) must be granted by platform administrators.
        role = requested_role if requested_role in ("candidate", "recruiter") else "candidate"
        phone = str(data.get("phone") or "").strip()

        def _optional_text(key):
            value = data.get(key)
            return value.strip() if isinstance(value, str) and value.strip() else None

        def _optional_number(key):
            value = data.get(key)
            if value is None or value == "":
                return None
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        # Profile fields collected by the signup form. Previously the register
        # endpoint dropped course/branch/year/company details, so candidates and
        # recruiters had to re-enter everything after verification.
        profile_updates = {
            "course": _optional_text("course"),
            "branch": _optional_text("branch"),
            "academic_year": _optional_text("academic_year"),
            "education_status": _optional_text("education_status"),
            "years_experience": _optional_number("years_experience"),
            "headline": _optional_text("headline"),
            "org_name": _optional_text("org_name"),
            "company_name": _optional_text("company_name") or _optional_text("org_name") or _optional_text("companyName"),
            "designation": _optional_text("designation"),
            "company_size": _optional_text("company_size"),
        }

        if not email or not password or not full_name:
            return jsonify({"error": "Full name, email, and password are required."}), 400

        is_strong, pass_err = validate_password_strength(password)
        if not is_strong:
            return jsonify({"error": pass_err}), 400

        db = get_mongo_db()

        # 1. Duplicate Account Check (Only verified accounts strictly block re-registration)
        existing_user = db.users.find_one({"email": email})
        now_utc = datetime.now(timezone.utc)
        pwd_hash = hash_password(password)

        if existing_user:
            if existing_user.get("is_email_verified"):
                return jsonify({
                    "isDuplicate": True,
                    "redirectUrl": "/login",
                    "message": "An account with this email already exists. Please log in."
                }), 409
            else:
                # Account was registered previously but NOT verified yet.
                # Update credentials & info, then proceed to issue a fresh OTP.
                user_id = str(existing_user.get("id") or existing_user["_id"])
                update_fields = {
                    "password_hash": pwd_hash,
                    "full_name": full_name,
                    "role": role,
                    "phone": phone or existing_user.get("phone"),
                    "updated_at": now_utc,
                }
                update_fields.update({
                    key: value for key, value in profile_updates.items() if value is not None
                })
                db.users.update_one(
                    {"_id": existing_user["_id"]},
                    {"$set": update_fields}
                )
        else:
            # 2. Insert User into MongoDB
            user_id = str(uuid.uuid4())
            db.users.insert_one({
                "id": user_id,
                "email": email,
                "password_hash": pwd_hash,
                "full_name": full_name,
                "role": role,
                "status": "active",
                "is_email_verified": False,
                "phone": phone or None,
                **profile_updates,
                "created_at": now_utc,
                "updated_at": now_utc,
            })

        # 3. Generate 6-digit OTP (server-side TTL is the source of truth)
        otp_code = generate_otp_code()
        otp_hash = hash_otp(otp_code)
        expires_at = now_utc + timedelta(seconds=OTP_TTL_SEC)

        # Invalidate old OTPs for registration
        db.email_otps.delete_many({"email": email, "purpose": "REGISTRATION_VERIFY"})

        # Insert new OTP
        db.email_otps.insert_one({
            "id": str(uuid.uuid4()),
            "email": email,
            "otp_hash": otp_hash,
            "purpose": "REGISTRATION_VERIFY",
            "expires_at": expires_at,
            "attempts_count": 0,
            "created_at": now_utc,
        })

        email_sent, email_err = send_otp_email_smtp(email, otp_code, "REGISTRATION_VERIFY")
        if not email_sent:
            print(f"[OTP] Registration email handoff warning recipient={safe_log_tag(email)}: {email_err}")
            return jsonify({
                "success": True,
                "warning": "Account created. If the verification email does not arrive, check spam or request a resend.",
                "email": email,
                "role": role,
                "otpRequired": True,
                "expiresInSec": OTP_TTL_SEC,
                "redirectUrl": f"/verify-otp?email={email}&purpose=REGISTRATION_VERIFY"
            }), 201

        return jsonify({
            "success": True,
            "email": email,
            "role": role,
            "otpRequired": True,
            "expiresInSec": OTP_TTL_SEC,
            "redirectUrl": f"/verify-otp?email={email}&purpose=REGISTRATION_VERIFY"
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Registration failed: {str(e)}"}), 500


@auth_bp.route("/api/auth/verify-otp", methods=["POST"])
def verify_otp():
    """Verify 6-digit numeric OTP via MongoDB. Server-side expiry + one-time-use enforced."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        email = data.get("email", "").strip().lower()
        otp_code = data.get("otp", "").strip()
        purpose = data.get("purpose", "REGISTRATION_VERIFY").strip()
        if purpose not in ("REGISTRATION_VERIFY", "FORGOT_PASSWORD"):
            purpose = "REGISTRATION_VERIFY"

        if not email or not otp_code:
            return jsonify({"error": "Email and OTP code are required."}), 400
        if not OTP_RE.match(otp_code):
            return jsonify({"error": "OTP code must be exactly 6 digits."}), 400

        db = get_mongo_db()

        # Lookup latest valid OTP
        record = db.email_otps.find_one({"email": email, "purpose": purpose}, sort=[("created_at", -1)])

        if not record:
            return jsonify({"error": "No OTP request found for this email. Please request a new code."}), 400

        now_utc = datetime.now(timezone.utc)
        expires_at = _as_aware_utc(record.get("expires_at"))
        if expires_at < now_utc:
            db.email_otps.delete_one({"_id": record["_id"]})
            print(f"[OTP] Verification rejected (expired) purpose={purpose} recipient={safe_log_tag(email)}")
            return jsonify({"error": "OTP code has expired after 2 minutes. Please click Resend Code.",
                            "expired": True}), 400

        if (record.get("attempts_count") or 0) >= OTP_MAX_ATTEMPTS:
            db.email_otps.delete_one({"_id": record["_id"]})
            return jsonify({"error": "Too many invalid attempts. Your verification code has been invalidated. Please request a new code."}), 429

        # Verify hash (HMAC-peppered; plain-SHA256 hashes are rejected)
        if not check_otp_hash(otp_code, record["otp_hash"]):
            db.email_otps.update_one({"_id": record["_id"]}, {"$inc": {"attempts_count": 1}})
            print(f"[OTP] Verification rejected (incorrect) purpose={purpose} recipient={safe_log_tag(email)}")
            return jsonify({"error": "Incorrect OTP code. Please check your email and try again."}), 400

        # OTP Verified Successfully!
        if purpose == "FORGOT_PASSWORD":
            # For password reset: create a tamper-proof reset token (valid for 15 mins)
            # and delete the consumed OTP
            db.email_otps.delete_many({"email": email, "purpose": purpose})
            reset_exp = int(datetime.now(timezone.utc).timestamp()) + 900
            reset_token = jwt.encode({
                "sub": email,
                "email": email,
                "purpose": "password_reset",
                "exp": reset_exp
            }, SWAMI_SECRET_KEY, algorithm="HS256")
            if isinstance(reset_token, bytes):
                reset_token = reset_token.decode("utf-8")

            return jsonify({
                "success": True,
                "message": "OTP verified successfully. You may now set your new password.",
                "email": email,
                "resetToken": reset_token,
                "redirectUrl": f"/forgot-password?step=2&email={email}&token={reset_token}"
            }), 200

        db.email_otps.delete_many({"email": email, "purpose": purpose})

        user_role = "candidate"
        user_doc = None
        credits_granted = 0.0
        if purpose == "REGISTRATION_VERIFY":
            db.users.update_one({"email": email}, {"$set": {"is_email_verified": True, "updated_at": now_utc, "last_login_at": now_utc}})
            user_doc = db.users.find_one({"email": email})
            if user_doc:
                user_role = user_doc.get("role", "candidate")
                resolved_user_id = str(user_doc.get("id") or user_doc["_id"])
                link_candidate_records_by_email(resolved_user_id, email)
                # Admin-configured one-time welcome credits (free plan)
                try:
                    credits_granted = grant_signup_free_credits(user_doc)
                except Exception as grant_err:
                    credits_granted = 0.0
                    print(f"[SIGNUP BONUS] Grant FAILED for {safe_log_tag(email)}: {grant_err}")
                if credits_granted and credits_granted > 0:
                    print(f"[SIGNUP BONUS] Granted {credits_granted} free credits to {safe_log_tag(email)} on first verification")
            else:
                credits_granted = 0.0

        user_role = str(user_role).lower().strip()
        target_dashboard = _dashboard_for_role(user_role)

        token = None
        refresh_tok = None
        user_payload = None
        if user_doc and purpose == "REGISTRATION_VERIFY":
            user_id = str(user_doc.get("id") or user_doc["_id"])
            token = _encode_access_jwt(user_id, email, user_role, user_doc.get("org_id"), user_doc.get("token_version", 1))
            refresh_tok = _issue_refresh_token(db, user_id)

            user_payload = {
                "id": user_id,
                "orgId": str(user_doc.get("org_id")) if user_doc.get("org_id") else None,
                "email": user_doc["email"],
                "fullName": user_doc.get("full_name", ""),
                "role": user_role,
                "status": user_doc.get("status", "active"),
                "isEmailVerified": True,
                "avatarUrl": user_doc.get("avatar_url"),
            }

        resp_data = {
            "success": True,
            "message": "Email verified successfully!",
            "role": user_role,
            "redirectUrl": target_dashboard,
            "creditsGranted": credits_granted if purpose == "REGISTRATION_VERIFY" else 0.0,
        }
        if token and user_payload:
            resp_data["token"] = token
            resp_data["access_token"] = token
            resp_data["user"] = user_payload

        resp = make_response(jsonify(resp_data), 200)
        if token:
            _set_auth_cookies(resp, token, user_role, refresh_tok)
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"OTP verification failed: {str(e)}"}), 500


@auth_bp.route("/api/auth/resend-otp", methods=["POST"])
def resend_otp():
    """Resend OTP with rate limiting; invalidates the previous OTP in MongoDB."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        email = data.get("email", "").strip().lower()
        purpose = data.get("purpose", "REGISTRATION_VERIFY").strip()
        if purpose not in ("REGISTRATION_VERIFY", "FORGOT_PASSWORD"):
            purpose = "REGISTRATION_VERIFY"

        if not _rate_allow(f"resend-otp:{_client_ip(request)}:{email}", 5, 300):
            return jsonify({"error": "Too many resend requests. Please try again later."}), 429
        if not email:
            return jsonify({"error": "Email is required."}), 400

        db = get_mongo_db()

        # Resend only for existing accounts (prevents arbitrary email bombing).
        # Return a uniform success response regardless of existence so the
        # endpoint cannot be used to enumerate registered emails.
        user = db.users.find_one({"email": email})
        if not user:
            print(f"[OTP] Resend rejected (unknown email) purpose={purpose} recipient={safe_log_tag(email)}")
            # Uniform response: the UI sees "email sent" either way. Only the
            # mailbox holder can observe nothing happened (they get no mail).
            return jsonify({
                "success": True,
                "message": "If this account exists, a new 6-digit code has been sent to your email.",
                "expiresInSec": OTP_TTL_SEC,
                "cooldownSec": OTP_RESEND_COOLDOWN_SEC
            }), 200

        # Check last OTP creation for cooldown
        last_otp = db.email_otps.find_one({"email": email, "purpose": purpose}, sort=[("created_at", -1)])

        now_utc = datetime.now(timezone.utc)
        if last_otp and last_otp.get("created_at"):
            created_at = _as_aware_utc(last_otp["created_at"])
            elapsed_sec = (now_utc - created_at).total_seconds()
            if elapsed_sec < OTP_RESEND_COOLDOWN_SEC:
                remaining = int(OTP_RESEND_COOLDOWN_SEC - elapsed_sec)
                return jsonify({
                    "error": f"Please wait {remaining} seconds before requesting a new OTP.",
                    "cooldownRemainingSec": remaining
                }), 429

        # Generate new 6-digit OTP (invalidates previous OTP below)
        otp_code = generate_otp_code()
        otp_hash = hash_otp(otp_code)
        expires_at = now_utc + timedelta(seconds=OTP_TTL_SEC)

        db.email_otps.delete_many({"email": email, "purpose": purpose})
        db.email_otps.insert_one({
            "id": str(uuid.uuid4()),
            "email": email,
            "otp_hash": otp_hash,
            "purpose": purpose,
            "expires_at": expires_at,
            "attempts_count": 0,
            "created_at": now_utc,
        })

        email_sent, email_err = send_otp_email_smtp(email, otp_code, purpose)
        if not email_sent:
            print(f"[OTP] Resend email handoff failed recipient={safe_log_tag(email)}: {email_err}")
            return jsonify({
                "error": "Failed to send the email. Please try again in a few moments."
            }), 502

        return jsonify({
            "success": True,
            "message": "A new 6-digit code has been sent to your email.",
            "expiresInSec": OTP_TTL_SEC,
            "cooldownSec": OTP_RESEND_COOLDOWN_SEC
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@auth_bp.route("/api/auth/otp-status", methods=["GET"])
def otp_status():
    """Server-truth OTP timer state so the UI countdown matches backend expiry."""
    try:
        email = (request.args.get("email", "") or "").strip().lower()
        purpose = (request.args.get("purpose", "REGISTRATION_VERIFY") or "").strip()
        if purpose not in ("REGISTRATION_VERIFY", "FORGOT_PASSWORD"):
            purpose = "REGISTRATION_VERIFY"
        if not email:
            return jsonify({"error": "Email is required."}), 400

        db = get_mongo_db()
        record = db.email_otps.find_one({"email": email, "purpose": purpose}, sort=[("created_at", -1)])

        now_utc = datetime.now(timezone.utc)
        if not record:
            # Deliberately opaque: do NOT tell the caller whether this email is
            # registered/has a pending OTP (enumeration oracle). UI treats this
            # exactly like "expired", which is an honest instruction to resend.
            return jsonify({"expired": True,
                            "expiresInSec": 0, "cooldownRemainingSec": 0,
                            "ttlSec": OTP_TTL_SEC,
                            "cooldownSec": OTP_RESEND_COOLDOWN_SEC}), 200

        expires_in = max(0, int((_as_aware_utc(record["expires_at"]) - now_utc).total_seconds()))
        cooldown_left = 0
        if record.get("created_at"):
            elapsed = (now_utc - _as_aware_utc(record["created_at"])).total_seconds()
            cooldown_left = max(0, int(OTP_RESEND_COOLDOWN_SEC - elapsed))

        return jsonify({"expired": expires_in <= 0,
                        "expiresInSec": expires_in,
                        "cooldownRemainingSec": cooldown_left,
                        "ttlSec": OTP_TTL_SEC,
                        "cooldownSec": OTP_RESEND_COOLDOWN_SEC}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


def _mint_session_response(user, user_role=None):
    now_utc = datetime.now(timezone.utc)
    db = get_mongo_db()
    if db is not None:
        db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": now_utc}})

    role = str(user_role or user.get("role") or "candidate").lower().strip()
    target_dashboard = _dashboard_for_role(role)
    user_id = str(user.get("id") or user["_id"])
    user_email = user.get("email", "")
    if role == "candidate":
        link_candidate_records_by_email(user_id, user_email)

    token = _encode_access_jwt(user_id, user_email, role, user.get("org_id"), user.get("token_version", 1))
    refresh_tok = _issue_refresh_token(db, user_id)

    user_payload = {
        "id": user_id,
        "orgId": str(user.get("org_id")) if user.get("org_id") else None,
        "email": user["email"],
        "fullName": user.get("full_name", ""),
        "role": role,
        "status": user.get("status", "active"),
        "isEmailVerified": True,
        "avatarUrl": user.get("avatar_url"),
    }

    resp = make_response(jsonify({
        "user": user_payload,
        "token": token,
        "access_token": token,
        "redirectUrl": target_dashboard
    }), 200)

    _set_auth_cookies(resp, token, role, refresh_tok)
    return resp


@auth_bp.route("/api/auth/oauth/google", methods=["POST"])
def oauth_google():
    """1-Click Google OAuth login and registration."""
    try:
        if not _rate_allow(f"oauth-google:{_client_ip(request)}", 30, 300):
            return jsonify({"error": "Too many requests. Please try again later."}), 429

        data = request.get_json(silent=True, force=True) or {}
        credential = data.get("credential") or data.get("token") or data.get("id_token")
        code = str(data.get("code") or "").strip()
        redirect_uri = str(data.get("redirect_uri") or "").strip()
        requested_role = data.get("role", "candidate").strip().lower()
        role = requested_role if requested_role in ("candidate", "recruiter") else "candidate"

        # Authorization-code flow: the browser sends the one-time code and the
        # client secret stays on the server. The resulting ID token is then
        # verified below exactly like a direct credential.
        if code and not credential:
            client_id = (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
            client_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
            if not client_id or not client_secret:
                return jsonify({"error": "Google OAuth is not configured on the server (missing GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET)."}), 503
            with httpx.Client(timeout=10.0) as client:
                token_res = client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "code": code,
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                    },
                )
            if token_res.status_code != 200:
                return jsonify({"error": "Failed to exchange Google authorization code."}), 400
            credential = (token_res.json() or {}).get("id_token")
            if not credential:
                return jsonify({"error": "Google did not return an identity token."}), 400

        if not credential:
            return jsonify({"error": "Google credential token is required."}), 400

        user_info = None
        try:
            with httpx.Client(timeout=8.0) as client:
                res = client.get(f"https://oauth2.googleapis.com/tokeninfo?id_token={credential}")
                if res.status_code == 200:
                    user_info = res.json()
        except Exception as net_err:
            print(f"[OAuth Google] Net verify error: {net_err}")

        if not user_info:
            return jsonify({"error": "Invalid or expired Google authorization token."}), 401

        # A token minted for another application must never sign a user in here.
        expected_aud = (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
        if expected_aud and str(user_info.get("aud") or "") != expected_aud:
            return jsonify({"error": "Google token was issued for a different application."}), 401
        if str(user_info.get("email_verified", "true")).lower() == "false":
            return jsonify({"error": "Your Google email address is not verified."}), 401

        email = str(user_info.get("email") or "").strip().lower()
        if not email:
            return jsonify({"error": "Google profile did not provide an email address."}), 400

        name = str(user_info.get("name") or email.split("@")[0]).strip()
        picture = user_info.get("picture")
        sub = str(user_info.get("sub") or "")

        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database service is temporarily unavailable."}), 503

        user = db.users.find_one({"email": email})
        if not user:
            now = datetime.now(timezone.utc)
            new_id = str(uuid.uuid4())
            user = {
                "id": new_id,
                "email": email,
                "full_name": name,
                "role": role,
                "is_email_verified": True,
                "status": "active",
                "auth_provider": "google",
                "google_id": sub,
                "avatar_url": picture,
                "created_at": now,
                "last_login_at": now
            }
            db.users.insert_one(user)
            if role == "candidate":
                grant_signup_free_credits(user)
        else:
            updates = {"last_login_at": datetime.now(timezone.utc), "is_email_verified": True}
            if picture and not user.get("avatar_url"):
                updates["avatar_url"] = picture
            if not user.get("google_id") and sub:
                updates["google_id"] = sub
            db.users.update_one({"_id": user["_id"]}, {"$set": updates})

        return _mint_session_response(user, user.get("role") or role)
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Google authentication failed: {str(e)}"}), 500


@auth_bp.route("/api/auth/oauth/github", methods=["POST"])
def oauth_github():
    """1-Click GitHub OAuth login and registration."""
    try:
        if not _rate_allow(f"oauth-github:{_client_ip(request)}", 30, 300):
            return jsonify({"error": "Too many requests. Please try again later."}), 429

        data = request.get_json(silent=True, force=True) or {}
        code = data.get("code")
        access_token = data.get("accessToken") or data.get("access_token")
        redirect_uri = str(data.get("redirect_uri") or "").strip()
        requested_role = data.get("role", "candidate").strip().lower()
        role = requested_role if requested_role in ("candidate", "recruiter") else "candidate"

        client_id = os.environ.get("GITHUB_CLIENT_ID", "")
        client_secret = os.environ.get("GITHUB_CLIENT_SECRET", "")

        if code and not access_token:
            if not client_id or not client_secret:
                return jsonify({"error": "GitHub OAuth is not configured on the server (missing GITHUB_CLIENT_ID)."}), 503
            exchange_payload = {"client_id": client_id, "client_secret": client_secret, "code": code}
            # GitHub requires redirect_uri to match the authorize request when it was supplied there.
            if redirect_uri:
                exchange_payload["redirect_uri"] = redirect_uri
            with httpx.Client(timeout=10.0) as client:
                res = client.post(
                    "https://github.com/login/oauth/access_token",
                    headers={"Accept": "application/json"},
                    data=exchange_payload
                )
                if res.status_code != 200:
                    return jsonify({"error": "Failed to exchange GitHub authorization code."}), 400
                token_data = res.json()
                access_token = token_data.get("access_token")

        if not access_token:
            return jsonify({"error": "GitHub authorization code or access token is required."}), 400

        gh_user = None
        gh_emails = []
        with httpx.Client(timeout=10.0) as client:
            user_res = client.get("https://api.github.com/user", headers={"Authorization": f"Bearer {access_token}"})
            if user_res.status_code != 200:
                return jsonify({"error": "Failed to retrieve GitHub user profile."}), 401
            gh_user = user_res.json()

            emails_res = client.get("https://api.github.com/user/emails", headers={"Authorization": f"Bearer {access_token}"})
            if emails_res.status_code == 200:
                gh_emails = emails_res.json()

        email = ""
        if isinstance(gh_emails, list) and gh_emails:
            for e in gh_emails:
                if e.get("primary") and e.get("verified"):
                    email = str(e.get("email") or "").strip().lower()
                    break
            if not email:
                for e in gh_emails:
                    if e.get("verified"):
                        email = str(e.get("email") or "").strip().lower()
                        break
        elif gh_user.get("email"):
            # Fallback only when GitHub /user/emails returned nothing (e.g. narrow scope)
            email = str(gh_user.get("email") or "").strip().lower()

        if not email:
            return jsonify({"error": "No verified email address found on your GitHub account."}), 400

        name = str(gh_user.get("name") or gh_user.get("login") or email.split("@")[0]).strip()
        avatar = gh_user.get("avatar_url")
        gh_id = str(gh_user.get("id") or "")

        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database service is temporarily unavailable."}), 503

        user = db.users.find_one({"email": email})
        if not user:
            now = datetime.now(timezone.utc)
            new_id = str(uuid.uuid4())
            user = {
                "id": new_id,
                "email": email,
                "full_name": name,
                "role": role,
                "is_email_verified": True,
                "status": "active",
                "auth_provider": "github",
                "github_id": gh_id,
                "avatar_url": avatar,
                "created_at": now,
                "last_login_at": now
            }
            db.users.insert_one(user)
            if role == "candidate":
                grant_signup_free_credits(user)
        else:
            updates = {"last_login_at": datetime.now(timezone.utc), "is_email_verified": True}
            if avatar and not user.get("avatar_url"):
                updates["avatar_url"] = avatar
            if not user.get("github_id") and gh_id:
                updates["github_id"] = gh_id
            db.users.update_one({"_id": user["_id"]}, {"$set": updates})

        return _mint_session_response(user, user.get("role") or role)
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"GitHub authentication failed: {str(e)}"}), 500


@auth_bp.route("/api/auth/login", methods=["POST"])
def login():
    """Authenticate user with Unverified Account Guard & Last Login Timestamp via MongoDB."""
    try:
        if not _rate_allow(f"login:{_client_ip(request)}", 30, 300):
            return jsonify({"error": "Too many login attempts. Please try again later."}), 429
        body = request.get_json(silent=True, force=True) or {}
        email = body.get("email", "").strip().lower()
        password = body.get("password", "")

        if not email or not password:
            return jsonify({"error": "Email and password are required."}), 400

        try:
            db = get_mongo_db()
            user = db.users.find_one({"email": email})
        except Exception as db_err:
            print(f"[Login] MongoDB database connection error: {db_err}")
            return jsonify({
                "error": "Database service is temporarily unavailable. Please make sure MongoDB is running."
            }), 503

        if not user:
            return jsonify({"error": "Invalid email or password. Please check your credentials or register."}), 401

        # Cryptographic password verification with transparent Argon2id migration
        stored_hash = user.get("password_hash") or ""
        is_valid, needs_rehash = verify_password(password, stored_hash)
        if not is_valid:
            return jsonify({"error": "Invalid email or password. Please check your credentials."}), 401

        if needs_rehash:
            try:
                upgraded_hash = hash_password(password)
                db.users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": upgraded_hash}})
                print(f"[SECURITY] Transparently upgraded password hash for {safe_log_tag(email)} to Argon2id.")
            except Exception as upg_err:
                print(f"[SECURITY WARNING] Failed to persist upgraded hash for {safe_log_tag(email)}: {upg_err}")

        # Check Unverified Guard
        if not user.get("is_email_verified"):
            return jsonify({
                "isUnverified": True,
                "email": email,
                "redirectUrl": f"/verify-otp?email={email}&purpose=REGISTRATION_VERIFY",
                "message": "Your email address is not verified yet. Please enter the 6-digit OTP code."
            }), 403

        # Update last login timestamp
        now_utc = datetime.now(timezone.utc)
        db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": now_utc}})

        user_role = str(user.get("role") or "candidate").lower().strip()
        target_dashboard = _dashboard_for_role(user_role)
        user_id = str(user.get("id") or user["_id"])
        user_email = user.get("email", "")
        if user_role == "candidate":
            link_candidate_records_by_email(user_id, user_email)

        token = _encode_access_jwt(user_id, user_email, user_role, user.get("org_id"), user.get("token_version", 1))
        refresh_tok = _issue_refresh_token(db, user_id)

        user_payload = {
            "id": user_id,
            "orgId": str(user.get("org_id")) if user.get("org_id") else None,
            "email": user["email"],
            "fullName": user.get("full_name", ""),
            "role": user_role,
            "status": user.get("status", "active"),
            "isEmailVerified": True,
            "avatarUrl": user.get("avatar_url"),
        }

        resp = make_response(jsonify({
            "user": user_payload,
            "token": token,
            "access_token": token,
            "redirectUrl": target_dashboard
        }), 200)

        # Set secure session cookies for SSR and authenticated requests
        _set_auth_cookies(resp, token, user_role, refresh_tok)
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Login failed: {str(e)}"}), 500


@auth_bp.route("/api/auth/logout", methods=["POST"])
def logout():
    """Revoke active session tokens and clear authentication cookies."""
    try:
        raw_access = request.cookies.get("tp_session") or ""
        auth_header = request.headers.get("Authorization", "")
        if not raw_access and auth_header.lower().startswith("bearer "):
            raw_access = auth_header[7:].strip()
        if raw_access:
            try:
                claims = jwt.decode(raw_access, SWAMI_SECRET_KEY, algorithms=[JWT_ALGORITHM, "HS256"], options={"verify_exp": False})
                if isinstance(claims, dict) and claims.get("jti"):
                    revoke_token(claims.get("jti"), claims.get("exp"))
            except Exception:
                pass
        raw_refresh = (request.cookies.get("tp_refresh") or "").strip()
        if raw_refresh:
            try:
                db = get_mongo_db()
                if db is not None:
                    r_hash = hashlib.sha256(raw_refresh.encode("utf-8")).hexdigest()
                    db.refresh_tokens.delete_one({"token_hash": r_hash})
            except Exception:
                pass
    except Exception:
        pass
    resp = make_response(jsonify({"success": True, "message": "Logged out successfully"}), 200)
    resp.delete_cookie("tp_session", path="/")
    resp.delete_cookie("tp_role", path="/")
    resp.delete_cookie("tp_refresh", path="/")
    # Support-view marker must not outlive the session (banner stuck after login).
    resp.delete_cookie("tp_impersonation", path="/")
    return resp


@auth_bp.route("/api/auth/me", methods=["GET"])
@auth_bp.route("/api/auth/profile", methods=["GET"])
@auth_bp.route("/api/v1/auth/me", methods=["GET"])
def get_current_user():
    """Return the authenticated user profile and roles for session validation."""
    try:
        claims, error = _authenticate_request()
        if error:
            return error

        user_id = str(claims.get("sub") or "")
        user_email = str(claims.get("email") or "").strip().lower()
        user = resolve_user(user_id) if user_id else None
        if not user and user_email:
            user = resolve_user(user_email)

        if not user:
            return jsonify({"success": False, "error": "Account not found or has been revoked."}), 401

        if str(user.get("status", "")).lower() not in ("active", "1", "true"):
            return jsonify({"success": False, "error": "Account is suspended"}), 403

        role = str(user.get("role") or claims.get("role") or "candidate").lower().strip()
        uid = str(user.get("id") or user.get("_id") or user_id)
        email = user.get("email") or user_email or ""
        full_name = user.get("full_name") or user.get("fullName") or user.get("name") or ""

        user_payload = {
            "id": uid,
            "email": email,
            "fullName": full_name,
            "name": full_name,
            "role": role,
            "status": user.get("status", "active"),
            "isSuperAdmin": role == "super_admin",
            "isOrgAdmin": role in ORG_DASHBOARD_ROLES,
            "isEmailVerified": bool(user.get("is_email_verified", True)),
            "orgId": str(user.get("org_id")) if user.get("org_id") else None,
            "phone": user.get("phone"),
            "avatarUrl": user.get("avatar_url"),
            "createdAt": str(user.get("created_at") or ""),
        }

        return jsonify({
            "success": True,
            "user": user_payload,
            "id": uid,
            "email": email,
            "role": role,
            "fullName": full_name,
            "name": full_name
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Failed to retrieve user: {str(e)}"}), 500


@auth_bp.route("/api/auth/refresh", methods=["POST"])
def refresh_token():
    """Refresh session token via single-use tp_refresh rotation (or tightly-bounded tp_session fallback)."""
    try:
        db = get_mongo_db()
        now_utc = datetime.now(timezone.utc)
        now_ts = now_utc.timestamp()

        user_id = None
        email = None
        role = "candidate"
        old_jti = None
        old_exp = None

        raw_refresh = (request.cookies.get("tp_refresh") or "").strip()
        if raw_refresh and db is not None:
            r_hash = hashlib.sha256(raw_refresh.encode("utf-8")).hexdigest()
            rec = db.refresh_tokens.find_one_and_delete({"token_hash": r_hash})
            if not rec:
                return jsonify({"error": "Invalid or already used refresh token."}), 401
            if _as_aware_utc(rec.get("expires_at")) <= now_utc:
                return jsonify({"error": "Refresh token expired. Please log in again."}), 401
            user_id = str(rec.get("user_id") or "")
        else:
            raw_token = request.cookies.get("tp_session")
            auth_header = request.headers.get("Authorization", "")
            if not raw_token and auth_header.startswith("Bearer "):
                raw_token = auth_header[7:].strip()

            if not raw_token:
                return jsonify({"error": "No token provided to refresh."}), 401

            try:
                payload = jwt.decode(raw_token, SWAMI_SECRET_KEY, algorithms=[JWT_ALGORITHM, "HS256"], options={"verify_exp": False})
            except Exception:
                return jsonify({"error": "Invalid token format."}), 401

            if payload.get("type") == "refresh":
                return jsonify({"error": "Invalid token type."}), 401

            old_jti = payload.get("jti")
            old_exp = payload.get("exp")
            if old_jti and is_token_revoked(old_jti):
                return jsonify({"error": "Session has been revoked. Please log in again."}), 401

            if old_exp is not None:
                try:
                    # Tight 24-hour renewal grace past access token expiry (never 30 days)
                    if (now_ts - float(old_exp)) > 86400:
                        return jsonify({"error": "Session expired beyond renewal window. Please log in again."}), 401
                except (ValueError, TypeError):
                    return jsonify({"error": "Malformed token expiry."}), 401

            user_id = payload.get("sub")
            email = payload.get("email")
            role = payload.get("role", "candidate")

        if not user_id and not email:
            return jsonify({"error": "Malformed token identity."}), 401

        # Authoritatively verify user still exists and is active in MongoDB
        user = None
        if db is not None:
            if user_id:
                user = resolve_user(user_id)
            if not user and email:
                user = db.users.find_one({"email": email.strip().lower()})

        if not user:
            return jsonify({"error": "Account not found or has been revoked."}), 401

        if str(user.get("status", "")).lower() not in ("active", "1", "true"):
            return jsonify({"error": "Account is suspended."}), 403

        if old_jti:
            revoke_token(old_jti, old_exp)

        role = str(user.get("role") or role).lower().strip()
        user_id = str(user.get("id") or user.get("_id") or user_id)
        email = user.get("email") or email

        new_token = _encode_access_jwt(user_id, email, role, user.get("org_id"), user.get("token_version", 1))
        new_refresh = _issue_refresh_token(db, user_id)

        resp = make_response(jsonify({"success": True, "token": new_token}), 200)
        _set_auth_cookies(resp, new_token, role, new_refresh)
        return resp
    except Exception as e:
        return jsonify({"error": f"Token refresh failed: {str(e)}"}), 500


@auth_bp.route("/api/auth/forgot-password", methods=["POST"])
def forgot_password():
    """Trigger Forgot Password OTP flow via MongoDB."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        email = data.get("email", "").strip().lower()
        if not email:
            return jsonify({"error": "Email is required."}), 400

        db = get_mongo_db()
        user = db.users.find_one({"email": email})

        if not user:
            return jsonify({"error": "No account found with this email address."}), 404

        # Generate Password Reset OTP
        otp_code = generate_otp_code()
        otp_hash = hash_otp(otp_code)
        now_utc = datetime.now(timezone.utc)
        expires_at = now_utc + timedelta(seconds=OTP_TTL_SEC)

        db.email_otps.delete_many({"email": email, "purpose": "FORGOT_PASSWORD"})
        db.email_otps.insert_one({
            "id": str(uuid.uuid4()),
            "email": email,
            "otp_hash": otp_hash,
            "purpose": "FORGOT_PASSWORD",
            "expires_at": expires_at,
            "attempts_count": 0,
            "created_at": now_utc,
        })

        email_sent, email_err = send_otp_email_smtp(email, otp_code, "FORGOT_PASSWORD")
        if not email_sent:
            print(f"[OTP] Forgot-password email handoff failed recipient={safe_log_tag(email)}: {email_err}")
            return jsonify({
                "error": "Failed to send the reset email. Please try again in a few moments."
            }), 502

        return jsonify({
            "success": True,
            "email": email,
            "expiresInSec": OTP_TTL_SEC,
            "redirectUrl": f"/forgot-password?step=2&email={email}"
        }), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@auth_bp.route("/api/auth/reset-password", methods=["POST"])
def reset_password():
    """Complete Password Reset after OTP or resetToken verification via MongoDB."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        email = data.get("email", "").strip().lower()
        otp_code = data.get("otp", "").strip()
        reset_token = (data.get("resetToken") or data.get("reset_token") or "").strip()
        new_password = data.get("newPassword", "")

        if not email or not new_password:
            return jsonify({"error": "Email and new password are required."}), 400
        if not otp_code and not reset_token:
            return jsonify({"error": "Either a valid 6-digit OTP code or reset token is required."}), 400

        db = get_mongo_db()
        now_utc = datetime.now(timezone.utc)
        verified = False

        # 1. Verify via cryptographic reset token (issued by /verify-otp)
        if reset_token:
            try:
                claims = jwt.decode(reset_token, SWAMI_SECRET_KEY, algorithms=["HS256", JWT_ALGORITHM])
                if str(claims.get("email", "")).lower() == email and claims.get("purpose") == "password_reset":
                    verified = True
            except Exception as token_err:
                print(f"[OTP] Reset-token verification notice: {token_err}")
                verified = False

        # 2. Verify via raw OTP if submitted directly on the reset-password form
        if not verified and otp_code:
            if not OTP_RE.match(otp_code):
                return jsonify({"error": "OTP code must be exactly 6 digits."}), 400

            record = db.email_otps.find_one({"email": email, "purpose": "FORGOT_PASSWORD"}, sort=[("created_at", -1)])
            if not record or _as_aware_utc(record.get("expires_at")) < now_utc:
                if record:
                    db.email_otps.delete_one({"_id": record["_id"]})
                print(f"[OTP] Password-reset rejected (expired/missing) recipient={safe_log_tag(email)}")
                return jsonify({"error": "Invalid or expired OTP code. Please request a new code.",
                                "expired": True}), 400

            if (record.get("attempts_count") or 0) >= OTP_MAX_ATTEMPTS:
                db.email_otps.delete_one({"_id": record["_id"]})
                return jsonify({"error": "Too many invalid attempts. Please request a new code."}), 429

            if not check_otp_hash(otp_code, record["otp_hash"]):
                db.email_otps.update_one({"_id": record["_id"]}, {"$inc": {"attempts_count": 1}})
                print(f"[OTP] Password-reset rejected (incorrect) recipient={safe_log_tag(email)}")
                return jsonify({"error": "Incorrect OTP code."}), 400

            verified = True

        if not verified:
            return jsonify({"error": "Invalid or expired verification. Please request a new code."}), 400

        is_strong, pass_err = validate_password_strength(new_password)
        if not is_strong:
            return jsonify({"error": pass_err}), 400

        # Update Password & Clean OTP. Bumping token_version invalidates every
        # access JWT minted before this reset, and refresh tokens are dropped.
        pwd_hash = hash_password(new_password)
        user_doc = db.users.find_one({"email": email}) or {}
        new_ver = int(user_doc.get("token_version") or 1) + 1
        db.users.update_one({"email": email}, {"$set": {"password_hash": pwd_hash, "is_email_verified": True, "updated_at": now_utc, "token_version": new_ver}})
        db.refresh_tokens.delete_many({"user_id": {"$in": [str(user_doc.get("id") or user_doc.get("_id") or ""), str(user_doc.get("_id") or "")]}})
        db.email_otps.delete_many({"email": email, "purpose": "FORGOT_PASSWORD"})

        return jsonify({
            "success": True,
            "message": "Password reset successfully. Please log in with your new password.",
            "redirectUrl": "/login"
        }), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@auth_bp.route("/api/auth/team-invite/accept", methods=["POST"])
def accept_team_invite():
    """Accept a workspace invite (single-use emailed token).

    Existing accounts must confirm their current password before joining a
    new workspace; brand-new accounts set their own password. The invite is
    consumed atomically, so a link can only be used once.
    """
    try:
        if not _rate_allow(f"team-invite:{_client_ip(request)}", 10, 300):
            return jsonify({"error": "Too many requests. Please try again later."}), 429

        data = request.get_json(silent=True, force=True) or {}
        token = str(data.get("token") or "").strip()
        full_name = str(data.get("fullName") or "").strip()
        password = data.get("password") or ""
        current_password = data.get("currentPassword") or ""
        if not token:
            return jsonify({"error": "Invitation token is required."}), 400

        db = get_mongo_db()
        invite = db.organization_invites.find_one({"token": token, "status": "pending"})
        if not invite:
            return jsonify({"error": "This invitation is invalid or has already been used."}), 404

        now_utc = datetime.now(timezone.utc)
        expires_at = invite.get("expires_at")
        if expires_at is not None and _as_aware_utc(expires_at) < now_utc:
            return jsonify({"error": "This invitation has expired. Ask your workspace admin for a new one."}), 410

        email = str(invite.get("email") or "").strip().lower()
        org_id = str(invite.get("org_id") or "").strip()
        role = str(invite.get("role") or "recruiter").strip().lower()
        if role not in ("recruiter", "hr", "admin", "org_admin", "interviewer"):
            role = "recruiter"
        if not email or not org_id:
            return jsonify({"error": "This invitation is malformed."}), 400

        existing = db.users.find_one({"email": email})

        if existing:
            stored_hash = existing.get("password_hash") or ""
            if stored_hash:
                if not current_password:
                    return jsonify({
                        "error": "An account with this email already exists. Enter its current password to join the workspace.",
                        "accountExists": True,
                    }), 401
                is_valid, _needs_rehash = verify_password(current_password, stored_hash)
                if not is_valid:
                    return jsonify({"error": "Incorrect password for the existing account.",
                                    "accountExists": True}), 401

            user_id = str(existing.get("id") or existing.get("_id"))
            updates = {"org_id": org_id, "updated_at": now_utc, "is_email_verified": True}
            # The invitation decides the workspace role, but a platform
            # super_admin is never demoted by accepting an invite.
            if str(existing.get("role") or "") != "super_admin":
                updates["role"] = role
            if password:
                is_strong, pass_err = validate_password_strength(password)
                if not is_strong:
                    return jsonify({"error": pass_err}), 400
                updates["password_hash"] = hash_password(password)
                updates["token_version"] = int(existing.get("token_version") or 1) + 1
                db.refresh_tokens.delete_many({"user_id": user_id})
            db.users.update_one({"_id": existing["_id"]}, {"$set": updates})
        else:
            if not full_name:
                return jsonify({"error": "Full name is required.", "accountExists": False}), 400
            is_strong, pass_err = validate_password_strength(password)
            if not is_strong:
                return jsonify({"error": pass_err}), 400
            user_id = str(uuid.uuid4())
            db.users.insert_one({
                "id": user_id,
                "email": email,
                "password_hash": hash_password(password),
                "full_name": full_name,
                "role": role,
                "org_id": org_id,
                "status": "active",
                # Possession of the emailed token proves mailbox ownership.
                "is_email_verified": True,
                "created_at": now_utc,
                "updated_at": now_utc,
            })

        consumed = db.organization_invites.update_one(
            {"_id": invite["_id"], "status": "pending"},
            {"$set": {"status": "accepted", "accepted_at": now_utc, "accepted_by": user_id}},
        )
        if consumed.modified_count != 1:
            return jsonify({"error": "This invitation has already been used."}), 409

        print(f"[TEAM INVITE] accepted org={org_id} role={role} user={safe_log_tag(email)}")
        return jsonify({
            "success": True,
            "message": "Invitation accepted. Please sign in.",
            "redirectUrl": "/login",
            "orgId": org_id,
            "role": role,
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500

