from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re


@dataclass
class Settings:
    database: Path = Path("data/scripy.sqlite3")
    api_keys: dict = field(default_factory=dict)
    origins: list = field(default_factory=list)
    allowed_hosts: list = field(default_factory=lambda: ["localhost", "127.0.0.1", "[::1]"])
    development: bool = False
    allow_private: bool = False
    max_active: int = 5
    max_jobs: int = 100
    retention_days: int = 30
    browser_enabled: bool = True
    admin_key: str = ""
    audit_days: int = 30
    accounts_enabled: bool = True
    registration_open: bool = True
    local_guest: bool = False
    max_users: int = 1000
    account_retention_days: int = 0

    def validate(self):
        if self.allow_private and not self.development:
            raise ValueError("Private-network collection is restricted to explicit local development mode.")
        if not self.development and not self.api_keys and not self.accounts_enabled:
            raise ValueError("Set SCRIPY_API_KEYS before starting production services. Use tools/dev.py for local development.")
        if not isinstance(self.api_keys, dict):
            raise ValueError("SCRIPY_API_KEYS must map keys to workspace IDs.")
        if not 1 <= self.retention_days <= 3650:
            raise ValueError("Retention must be between 1 and 3650 days.")
        if not 1 <= self.audit_days <= 365:
            raise ValueError("Audit retention must be between 1 and 365 days.")
        if self.local_guest and not self.development:
            raise ValueError("The legacy local workspace is only available in development.")
        if not 1 <= self.max_users <= 100000:
            raise ValueError("Account quota must be between 1 and 100000.")
        if not 0 <= self.account_retention_days <= 3650:
            raise ValueError('Account collection retention must be 0 (until deleted) or up to 3650 days.')
        if self.admin_key and (not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", self.admin_key) or "REPLACE_WITH" in self.admin_key or self.admin_key in self.api_keys):
            raise ValueError("The owner key must be a separate random key of at least 32 characters.")
        if not self.allowed_hosts or "*" in self.allowed_hosts or "*" in self.origins:
            raise ValueError("Configure explicit hosts and frontend origins.")
        for token, owner in self.api_keys.items():
            if not isinstance(token, str) or not 32 <= len(token) <= 256 or "REPLACE_WITH" in token or not re.fullmatch(r"[A-Za-z0-9_-]+", token) or not isinstance(owner, str) or not re.fullmatch(r"[\w-]{1,64}", owner):
                raise ValueError("Each API key must have at least 32 characters and map to a workspace ID.")
        if not 1 <= self.max_active <= 20 or not 1 <= self.max_jobs <= 1000:
            raise ValueError("Workspace quotas are outside supported limits.")
        return self

    @classmethod
    def from_env(cls):
        split = lambda name, default: [part.strip() for part in os.environ.get(name, default).split(",") if part.strip()]
        database = Path(os.environ.get("SCRIPY_DATABASE", "data/scripy.sqlite3"))
        admin_key = os.environ.get("SCRIPY_ADMIN_KEY", "")
        key_file = database.parent / "admin.key"
        if not admin_key and os.environ.get("SCRIPY_ENV") == "development" and key_file.is_file():
            admin_key = key_file.read_text(encoding="utf-8").strip()
        return cls(database=database, admin_key=admin_key,
            accounts_enabled=os.environ.get('SCRIPY_ACCOUNTS_ENABLED','1')=='1',
            registration_open=os.environ.get('SCRIPY_REGISTRATION_OPEN','1')=='1',
            local_guest=os.environ.get('SCRIPY_LOCAL_GUEST','0')=='1',
            max_users=int(os.environ.get('SCRIPY_MAX_USERS',1000)),
            account_retention_days=int(os.environ.get('SCRIPY_ACCOUNT_RETENTION_DAYS',0)),
            api_keys=json.loads(os.environ.get("SCRIPY_API_KEYS", "{}")),
            origins=split("SCRIPY_CORS_ORIGINS", ""), allowed_hosts=split("SCRIPY_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]"),
            development=os.environ.get("SCRIPY_ENV") == "development",
            allow_private=os.environ.get("SCRIPY_ALLOW_PRIVATE") == "1",
            max_active=int(os.environ.get("SCRIPY_MAX_ACTIVE_JOBS", 5)), max_jobs=int(os.environ.get("SCRIPY_MAX_SAVED_JOBS", 100)),
            retention_days=int(os.environ.get("SCRIPY_RETENTION_DAYS", 30)),
            audit_days=int(os.environ.get("SCRIPY_AUDIT_DAYS", 30)),
            browser_enabled=os.environ.get("SCRIPY_BROWSER_ENABLED", "1") == "1").validate()
