"""Platform settings, read from ``BENCHTOP_*`` environment variables.

Course engines have their own settings (``engines/<engine>/settings.py``); this
file holds what every course shares: where content lives, accounts, the
database, the runner and the shared-scenario rules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def env_list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


def env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in ("1", "true", "yes", "on")


AUTH_MODES = ("auto", "open", "accounts", "ldap")


@dataclass
class LdapSettings:
    """LDAP / Active Directory sign-in. Configured when ``url`` is set."""

    url: str = field(default_factory=lambda: env("BENCHTOP_LDAP_URL"))  # ldap://host:389 or ldaps://host:636
    start_tls: bool = field(default_factory=lambda: env_bool("BENCHTOP_LDAP_START_TLS", False))
    # Verify the server certificate (ldaps / StartTLS). Point ca_file at your CA bundle.
    tls_verify: bool = field(default_factory=lambda: env_bool("BENCHTOP_LDAP_TLS_VERIFY", True))
    ca_file: str = field(default_factory=lambda: env("BENCHTOP_LDAP_CA_FILE"))
    # Service account used to find the user's DN. Empty binds anonymously for the search.
    bind_dn: str = field(default_factory=lambda: env("BENCHTOP_LDAP_BIND_DN"))
    bind_password: str = field(default_factory=lambda: env("BENCHTOP_LDAP_BIND_PASSWORD"))
    user_base: str = field(default_factory=lambda: env("BENCHTOP_LDAP_USER_BASE"))
    # {username} is replaced with the escaped login name. AD: (sAMAccountName={username})
    user_filter: str = field(default_factory=lambda: env("BENCHTOP_LDAP_USER_FILTER", "(uid={username})"))
    username_attr: str = field(default_factory=lambda: env("BENCHTOP_LDAP_USERNAME_ATTR", "uid"))
    display_name_attr: str = field(default_factory=lambda: env("BENCHTOP_LDAP_DISPLAY_NAME_ATTR", "cn"))
    email_attr: str = field(default_factory=lambda: env("BENCHTOP_LDAP_EMAIL_ATTR", "mail"))
    # Groups: read from the user's memberOf, or searched under group_base.
    group_base: str = field(default_factory=lambda: env("BENCHTOP_LDAP_GROUP_BASE"))
    group_filter: str = field(default_factory=lambda: env("BENCHTOP_LDAP_GROUP_FILTER", "(|(member={dn})(uniqueMember={dn})(memberUid={username}))"))
    # Members of this group are Benchtop admins (synced at every sign-in).
    admin_group: str = field(default_factory=lambda: env("BENCHTOP_LDAP_ADMIN_GROUP"))
    # When set, only members of this group may sign in.
    required_group: str = field(default_factory=lambda: env("BENCHTOP_LDAP_REQUIRED_GROUP"))
    timeout_s: float = field(default_factory=lambda: float(env("BENCHTOP_LDAP_TIMEOUT", "8")))
    # Shown on the sign-in form, e.g. "Sign in with your ACME account".
    label: str = field(default_factory=lambda: env("BENCHTOP_LDAP_LABEL", "Sign in with your directory account"))
    # Local accounts (e.g. the bootstrap admin) can still sign in when LDAP is on.
    allow_local: bool = field(default_factory=lambda: env_bool("BENCHTOP_LDAP_ALLOW_LOCAL", True))
    # Let a directory user take over a local account with the same username (migration).
    link_local: bool = field(default_factory=lambda: env_bool("BENCHTOP_LDAP_LINK_LOCAL", False))

    @property
    def configured(self) -> bool:
        return bool(self.url and self.user_base)


@dataclass
class Settings:
    port: int = field(default_factory=lambda: int(env("BENCHTOP_PORT", "8000")))
    # Where courses live. Several folders separated by ":" (e.g. the built-in courses and
    # your team's own, "/app/courses:/app/team-courses"); each holds <id>/course.yaml.
    courses_dirs: list[Path] = field(default_factory=lambda: [
        Path(d) for d in env("BENCHTOP_COURSES_DIR", str(ROOT / "courses")).split(os.pathsep) if d.strip()])
    static_dir: Path = field(default_factory=lambda: Path(env("BENCHTOP_STATIC_DIR", str(ROOT / "web" / "dist"))))
    # Courses to serve, by id. Empty serves every course found.
    courses: list[str] = field(default_factory=lambda: env_list("BENCHTOP_COURSES"))
    # Courses never to serve, by id, even if found or listed above: switch off built-in
    # courses and keep your own. "builtin" stands for every course in the first folder.
    courses_disabled: list[str] = field(default_factory=lambda: env_list("BENCHTOP_COURSES_DISABLED"))
    title: str = field(default_factory=lambda: env("BENCHTOP_TITLE", "Benchtop"))
    # Code execution
    runner_url: str = field(default_factory=lambda: env("BENCHTOP_RUNNER_URL"))
    run_timeout: float = field(default_factory=lambda: float(env("BENCHTOP_RUN_TIMEOUT", "30")))
    runs_enabled: bool = field(default_factory=lambda: env_bool("BENCHTOP_RUNS_ENABLED", True))
    reload: bool = field(default_factory=lambda: env_bool("BENCHTOP_RELOAD", False))  # re-read lessons on change (authors)
    environment: str = field(default_factory=lambda: env("BENCHTOP_ENVIRONMENT", "lab"))
    # Persistence and accounts
    database_url: str = field(default_factory=lambda: env("BENCHTOP_DATABASE_URL"))
    # auto: LDAP when BENCHTOP_LDAP_URL is set, otherwise local accounts.
    # open: no sign-in at all (a lab on your own machine).
    auth: str = field(default_factory=lambda: env("BENCHTOP_AUTH", "auto"))
    signup: str = field(default_factory=lambda: env("BENCHTOP_SIGNUP", "open"))  # open | closed (admins create users)
    admin_username: str = field(default_factory=lambda: env("BENCHTOP_ADMIN_USERNAME"))
    admin_password: str = field(default_factory=lambda: env("BENCHTOP_ADMIN_PASSWORD"))
    cookie_secure: bool = field(default_factory=lambda: env_bool("BENCHTOP_COOKIE_SECURE", False))
    session_days: int = field(default_factory=lambda: int(env("BENCHTOP_SESSION_DAYS", "30")))
    ldap: LdapSettings = field(default_factory=LdapSettings)
    # Who may change a course's shared scenario (faults, traffic): everyone | admins
    scenario_control: str = field(default_factory=lambda: env("BENCHTOP_SCENARIO_CONTROL", "everyone"))
    # Faults a lesson injects are cleared automatically after this long.
    fault_ttl_s: int = field(default_factory=lambda: int(env("BENCHTOP_FAULT_TTL", "900")))

    @property
    def courses_dir(self) -> Path:
        """The first course folder (the built-in courses in the image)."""
        return self.courses_dirs[0]

    @property
    def auth_mode(self) -> str:
        """The mode in force: ``open``, ``accounts`` or ``ldap``."""
        mode = self.auth if self.auth in AUTH_MODES else "auto"
        if mode == "auto":
            return "ldap" if self.ldap.configured else "accounts"
        if mode == "ldap" and not self.ldap.configured:
            raise ValueError("BENCHTOP_AUTH=ldap needs BENCHTOP_LDAP_URL and BENCHTOP_LDAP_USER_BASE")
        return mode
