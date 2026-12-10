# SPDX-License-Identifier: MIT
"""Local actor authentication and role-based authorization.

Modes
-----
* **Single-user mode** (the v1 behaviour): while the ``users`` table is empty, every
  operation is allowed and the free-text ``actor`` is recorded as-is.
* **Multi-user mode**: enabled by :func:`bootstrap` (creates the first ``lead``).
  From then on every operation requires an authenticated, active user with the right
  role. It cannot be switched off: users are never deleted and the last active lead
  can be neither deactivated nor demoted.

Roles: ``programmer`` (owns and programs outputs), ``validator`` (independently QCs
outputs), ``lead`` (administers studies, assignments, imports and users), ``viewer``
(read-only; mirrors Zeal's team role of the same name). A user can
hold several roles, but separation of duties is enforced per deliverable: its
validator can never be its owner (see :mod:`protocol_tracker.qc`).

Credentials: PBKDF2-HMAC-SHA256 password hashes (iterations stored per hash), random
session tokens stored only as SHA-256 hashes, and lockout after repeated failures.

Threat model: this is *procedural* control and attribution for a local, offline tool.
Anyone who can write the SQLite file (or holds PostgreSQL credentials) can bypass it;
protect the database file / server accordingly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import hashlib
import hmac
import re
import secrets
from typing import Any, Iterable

from .db import TrackerDatabase
from .models import AuthenticationError, ConflictError, NotFoundError, PermissionDeniedError, ValidationError, utc_now

ROLES = ("programmer", "validator", "lead", "viewer")
#: How Zeal team roles (zeal/team.py: admin, lead, programmer, viewer) map onto tracker roles
#: when users are provisioned through single sign-on (see protocol_tracker.wsgi / zeal_plugin).
ZEAL_ROLE_MAP: dict[str, tuple[str, ...]] = {
    "admin": ("lead",),
    "lead": ("lead",),
    "programmer": ("programmer",),
    "validator": ("validator",),
    "qc": ("validator",),
    "viewer": ("viewer",),
}
PBKDF2_ITERATIONS = 600_000  # OWASP 2023 recommendation for PBKDF2-HMAC-SHA256
MIN_PASSWORD_LENGTH = 10
SESSION_HOURS = 12
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 5
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{1,119}$")

# Permission -> roles allowed. "owner" means: the deliverable's assigned owner (object level).
PERMISSIONS: dict[str, tuple[str, ...]] = {
    "read": ("programmer", "validator", "lead", "viewer"),
    "study.write": ("lead",),
    "catalog.write": ("lead",),
    "deliverable.create": ("lead",),
    "deliverable.delete": ("lead",),
    "deliverable.assign": ("lead",),
    "deliverable.edit": ("lead", "owner"),
    "deliverable.status": ("lead", "owner"),
    "spec.write": ("lead", "owner"),
    "protocol.import": ("lead",),
    "flags.resolve": ("lead", "owner"),
    "users.manage": ("lead",),
}

_DUMMY_HASH = f"pbkdf2_sha256${PBKDF2_ITERATIONS}${'0' * 32}${'0' * 64}"


# ---- Model ------------------------------------------------------------------------------------------

@dataclass
class User:
    id: int
    username: str
    display_name: str
    roles: list[str]
    active: bool
    created_at: str
    last_login_at: str | None = None
    locked_until: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, repr=False)

    def has_role(self, role: str) -> bool:
        return role in self.roles

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "roles": list(self.roles),
            "active": self.active,
            "created_at": self.created_at,
            "last_login_at": self.last_login_at,
            "locked": bool(self.locked_until and self.locked_until > utc_now()),
        }


def _row_to_user(row: Any) -> User:
    return User(
        id=int(row["id"]),
        username=row["username"],
        display_name=row["display_name"],
        roles=[r for r in str(row["roles"] or "").split(",") if r],
        active=bool(row["active"]),
        created_at=row["created_at"],
        last_login_at=row["last_login_at"],
        locked_until=row["locked_until"],
    )


# ---- Passwords & tokens -----------------------------------------------------------------------------

def hash_password(password: str, *, iterations: int | None = None) -> str:
    iters = int(iterations or PBKDF2_ITERATIONS)
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), iters).hex()
    return f"pbkdf2_sha256${iters}${salt}${digest}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iters, salt, digest = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), int(iters)).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(check, digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _validate_password(password: str, username: str) -> str:
    pw = str(password or "")
    if len(pw) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if pw.lower() == username.lower():
        raise ValidationError("Password must differ from the username.")
    return pw


def _validate_username(username: str) -> str:
    name = str(username or "").strip()
    if not USERNAME_PATTERN.fullmatch(name):
        raise ValidationError(
            "Username must be 2-120 characters: letters, digits and . _ @ + - (e.g. prog-01@example.com)."
        )
    return name


def _validate_roles(roles: Iterable[str]) -> list[str]:
    out = sorted({str(r).strip().lower() for r in roles if str(r).strip()})
    bad = [r for r in out if r not in ROLES]
    if bad:
        raise ValidationError(f"Unknown role(s): {', '.join(bad)}. Valid roles: {', '.join(ROLES)}.")
    if not out:
        raise ValidationError("A user needs at least one role.")
    return out


# ---- Mode -------------------------------------------------------------------------------------------

def multi_user_enabled(db: TrackerDatabase) -> bool:
    """True once any user exists. Memoized only when True (the mode can never switch back)."""
    if getattr(db, "_multi_user", False):
        return True
    row = db.query_one("SELECT COUNT(*) AS n FROM users")
    enabled = bool(row and int(row["n"]) > 0)
    if enabled and not db.in_transaction:
        db._multi_user = True  # type: ignore[attr-defined]
    return enabled


# ---- Users ------------------------------------------------------------------------------------------

def get_user(db: TrackerDatabase, username: str) -> User:
    row = db.query_one("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (str(username or "").strip(),))
    if row is None:
        raise NotFoundError(f"User '{username}' not found.")
    return _row_to_user(row)


def find_user(db: TrackerDatabase, username: str) -> User | None:
    try:
        return get_user(db, username)
    except NotFoundError:
        return None


def list_users(db: TrackerDatabase, *, include_inactive: bool = True) -> list[User]:
    sql = "SELECT * FROM users" + ("" if include_inactive else " WHERE active = 1") + " ORDER BY id ASC"
    return [_row_to_user(r) for r in db.query(sql)]


def _insert_user(db: TrackerDatabase, username: str, password: str, roles: list[str], display_name: str,
                 created_by: str) -> User:
    now = utc_now()
    if find_user(db, username) is not None:
        raise ConflictError(f"User '{username}' already exists.")
    uid = db.insert(
        "INSERT INTO users(username, display_name, roles, active, password_hash, password_changed_at, "
        "created_at, created_by, updated_at) VALUES(?, ?, ?, 1, ?, ?, ?, ?, ?)",
        (username, (display_name or username).strip()[:120], ",".join(roles), hash_password(password), now, now,
         created_by, now),
    )
    db.record_audit(actor=created_by, entity_type="user", entity_id=uid, action="user_create",
                    new_value={"username": username, "roles": roles})
    return get_user(db, username)


def bootstrap(db: TrackerDatabase, *, username: str, password: str, display_name: str = "") -> User:
    """Create the first user (a lead) and switch the tracker into multi-user mode. Only works once."""
    name = _validate_username(username)
    pw = _validate_password(password, name)
    with db.tx():
        if multi_user_enabled(db):
            raise ConflictError("Multi-user mode is already enabled; ask a lead to create your account.")
        user = _insert_user(db, name, pw, ["lead"], display_name, created_by=name)
        db.record_audit(actor=name, entity_type="system", entity_id="auth", action="multi_user_enabled",
                        new_value={"first_lead": name})
        db.bump_revision()
    return user


def create_user(db: TrackerDatabase, *, actor: str, username: str, password: str, roles: Iterable[str],
                display_name: str = "") -> User:
    require(db, actor, "users.manage")
    if not multi_user_enabled(db):
        raise ValidationError("Run the bootstrap step first to create the first lead.")
    name = _validate_username(username)
    pw = _validate_password(password, name)
    role_list = _validate_roles(roles)
    with db.tx():
        user = _insert_user(db, name, pw, role_list, display_name, created_by=actor)
        db.bump_revision()
    return user


def map_roles(external_roles: Iterable[str], role_map: dict[str, tuple[str, ...]] | None = None) -> list[str]:
    """Translate host-application roles (e.g. Zeal's) into tracker roles; unknown roles are ignored."""
    mapping = ZEAL_ROLE_MAP if role_map is None else role_map
    out: set[str] = set()
    for role in external_roles:
        out.update(mapping.get(str(role).strip().lower(), ()))
    return sorted(out)


def provision_user(db: TrackerDatabase, username: str, roles: Iterable[str], *, display_name: str = "",
                   source: str = "sso") -> User:
    """Create a single-sign-on user (random unusable password; the host authenticates them).

    Used by embedding hosts on first sight of a user. Creating the very first user this way
    also switches the tracker into multi-user mode.
    """
    name = _validate_username(username)
    role_list = _validate_roles(roles)
    with db.tx():
        existing = find_user(db, name)
        if existing is not None:
            return existing
        user = _insert_user(db, name, secrets.token_urlsafe(32) + "Aa1!", role_list, display_name, created_by=source)
        db.record_audit(actor=source, entity_type="user", entity_id=user.id, action="user_provisioned",
                        new_value={"username": name, "roles": role_list, "source": source})
        db.bump_revision()
    db._multi_user = True  # type: ignore[attr-defined]
    return user


def _active_leads(db: TrackerDatabase) -> list[User]:
    return [u for u in list_users(db, include_inactive=False) if u.has_role("lead")]


def update_user(db: TrackerDatabase, *, actor: str, username: str, roles: Iterable[str] | None = None,
                active: bool | None = None, display_name: str | None = None) -> User:
    require(db, actor, "users.manage")
    user = get_user(db, username)
    new_roles = _validate_roles(roles) if roles is not None else user.roles
    new_active = user.active if active is None else bool(active)
    leads = _active_leads(db)
    if user.has_role("lead") and user.active and (not new_active or "lead" not in new_roles) and len(leads) <= 1:
        raise ConflictError("Cannot deactivate or demote the last active lead.")
    now = utc_now()
    with db.tx():
        db.execute(
            "UPDATE users SET roles = ?, active = ?, display_name = ?, updated_at = ? WHERE id = ?",
            (",".join(new_roles), 1 if new_active else 0,
             (display_name if display_name is not None else user.display_name).strip()[:120], now, user.id),
        )
        if not new_active:
            db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, user.id))
        db.record_audit(actor=actor, entity_type="user", entity_id=user.id, action="user_update",
                        old_value={"roles": user.roles, "active": user.active},
                        new_value={"roles": new_roles, "active": new_active})
        db.bump_revision()
    return get_user(db, username)


def set_password(db: TrackerDatabase, *, actor: str, username: str, new_password: str,
                 current_password: str | None = None) -> User:
    """Users change their own password (current password required); leads can reset anyone's."""
    user = get_user(db, username)
    if actor.lower() == user.username.lower():
        _require_user(db, actor)
        # Self-service always needs the current password (a hijacked session must not lock the owner out).
        row = db.query_one("SELECT password_hash FROM users WHERE id = ?", (user.id,))
        if current_password is None or not verify_password(current_password, row["password_hash"]):
            raise AuthenticationError("Current password is incorrect.")
    else:
        require(db, actor, "users.manage")
    pw = _validate_password(new_password, user.username)
    now = utc_now()
    with db.tx():
        db.execute(
            "UPDATE users SET password_hash = ?, password_changed_at = ?, failed_logins = 0, locked_until = NULL, "
            "updated_at = ? WHERE id = ?",
            (hash_password(pw), now, now, user.id),
        )
        db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, user.id))
        db.record_audit(actor=actor, entity_type="user", entity_id=user.id, action="password_change",
                        detail="self-service" if actor.lower() == user.username.lower() else "reset by lead")
        db.bump_revision()
    return get_user(db, username)


# ---- Authentication ---------------------------------------------------------------------------------

def authenticate(db: TrackerDatabase, username: str, password: str, *, client: str = "api") -> User:
    """Verify a password (constant-time, lockout-aware). Failures are audited."""
    row = db.query_one("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (str(username or "").strip(),))
    now = utc_now()
    if row is None:
        verify_password(str(password or ""), _DUMMY_HASH)  # same cost as a real check: no user enumeration by timing
        _audit_failure(db, username, "unknown user", client)
        raise AuthenticationError("Invalid username or password.")
    user = _row_to_user(row)
    if row["locked_until"] and row["locked_until"] > now:
        _audit_failure(db, user.username, "account locked", client)
        raise AuthenticationError(f"Account locked after repeated failures; try again after {row['locked_until']}.")
    if not verify_password(str(password or ""), row["password_hash"]):
        failures = int(row["failed_logins"]) + 1
        locked = None
        if failures >= MAX_FAILED_LOGINS:
            locked = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=LOCKOUT_MINUTES)).replace(
                microsecond=0).isoformat()
            failures = 0
        with db.tx():
            db.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?", (failures, locked, user.id))
        _audit_failure(db, user.username, "bad password" + (" (account locked)" if locked else ""), client)
        raise AuthenticationError("Invalid username or password.")
    if not user.active:
        _audit_failure(db, user.username, "inactive account", client)
        raise AuthenticationError("Account is deactivated.")
    with db.tx():
        db.execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = ? WHERE id = ?",
                   (now, user.id))
    return get_user(db, user.username)


def _audit_failure(db: TrackerDatabase, username: str, reason: str, client: str) -> None:
    db.record_audit(actor=str(username or "?")[:120], entity_type="auth", entity_id=client, action="login_failed",
                    detail=reason)


def login(db: TrackerDatabase, username: str, password: str, *, client: str = "api") -> tuple[str, User, str]:
    """Authenticate and open a session. Returns (bearer token, user, expires_at)."""
    user = authenticate(db, username, password, client=client)
    token = "ptk_" + secrets.token_urlsafe(32)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    expires = (now + dt.timedelta(hours=SESSION_HOURS)).isoformat()
    with db.tx():
        db.execute(
            "INSERT INTO auth_sessions(user_id, token_hash, client, created_at, expires_at) VALUES(?, ?, ?, ?, ?)",
            (user.id, _token_hash(token), client, now.isoformat(), expires),
        )
        db.record_audit(actor=user.username, entity_type="auth", entity_id=client, action="login")
    return token, user, expires


def resolve_session(db: TrackerDatabase, token: str) -> User:
    if not token:
        raise AuthenticationError("Authentication required.")
    row = db.query_one(
        "SELECT s.expires_at, s.revoked_at, u.* FROM auth_sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ?",
        (_token_hash(token),),
    )
    if row is None or row["revoked_at"] is not None:
        raise AuthenticationError("Session is invalid or signed out.")
    if row["expires_at"] <= utc_now():
        raise AuthenticationError("Session expired; sign in again.")
    user = _row_to_user(row)
    if not user.active:
        raise AuthenticationError("Account is deactivated.")
    return user


def logout(db: TrackerDatabase, token: str) -> None:
    with db.tx():
        db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                   (utc_now(), _token_hash(token)))


# ---- Authorization ----------------------------------------------------------------------------------

def _require_user(db: TrackerDatabase, actor: str) -> User:
    user = find_user(db, actor)
    if user is None or not user.active:
        raise PermissionDeniedError(f"'{actor}' is not an active user of this tracker.")
    return user


def require(db: TrackerDatabase, actor: str, permission: str, *, owner: str | None = None) -> User | None:
    """Authorize ``actor`` for ``permission`` (no-op in single-user mode). ``owner`` enables owner rules."""
    if not multi_user_enabled(db):
        return None
    if permission not in PERMISSIONS:
        raise ValueError(f"Unknown permission '{permission}'.")
    user = _require_user(db, actor)
    allowed = PERMISSIONS[permission]
    if any(user.has_role(r) for r in allowed if r != "owner"):
        return user
    if "owner" in allowed and owner and owner.lower() == user.username.lower():
        return user
    who = " or ".join(("the deliverable owner" if r == "owner" else f"a {r}") for r in allowed)
    raise PermissionDeniedError(f"{user.username} may not perform '{permission}': requires {who}.")


def validate_assignment(db: TrackerDatabase, owner: str, qc_owner: str) -> None:
    """Multi-user mode: owner must be an active programmer, qc_owner an active validator, and never the same person."""
    if not multi_user_enabled(db):
        return
    if owner:
        u = find_user(db, owner)
        if u is None or not u.active or not u.has_role("programmer"):
            raise ValidationError(f"Owner '{owner}' must be an active user with the programmer role.")
    if qc_owner:
        v = find_user(db, qc_owner)
        if v is None or not v.active or not v.has_role("validator"):
            raise ValidationError(f"QC owner '{qc_owner}' must be an active user with the validator role.")
    if owner and qc_owner and owner.lower() == qc_owner.lower():
        raise PermissionDeniedError("Separation of duties: the validator (QC owner) cannot be the owner.")
