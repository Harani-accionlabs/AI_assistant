"""Where the policy file and database live, and who the user is. Used by the server, CLI and web page."""
import os
import pathlib
import re

from .policy import load_policy
from .service import LeaveService
from .store import Store

ROOT = pathlib.Path(__file__).resolve().parent.parent


def policy_path():
    return os.environ.get("LEAVE_POLICY", ROOT / "config" / "policy.yaml")


def db_path():
    return os.environ.get("LEAVE_DB", ROOT / "data" / "leave.db")


def make_service():
    return LeaveService(load_policy(policy_path()), Store(db_path()))


def default_user():
    return os.environ.get("LEAVE_USER", "dev-user")


def clean_user_id(text):
    """User ids end up in database rows and process settings, so only plain characters are allowed."""
    t = (text or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._@+-]{1,64}", t):
        raise ValueError("The user name must be 1 to 64 letters, numbers or . _ @ + - (no spaces).")
    return t
