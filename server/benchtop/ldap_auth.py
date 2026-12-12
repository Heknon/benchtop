"""Sign in against LDAP or Active Directory.

The flow every directory supports:

1. bind as the service account (or anonymously) and search ``user_base`` with
   ``user_filter`` for exactly one entry;
2. bind as that entry's DN with the password the person typed: the directory,
   not Benchtop, decides whether it is right;
3. read the person's groups (``memberOf``, or a search under ``group_base``) to
   enforce ``required_group`` and to grant admin to ``admin_group``.

Benchtop never stores directory passwords. A directory user gets a Benchtop
account on first sign-in (for progress, drafts and paths), refreshed each time.
"""

from __future__ import annotations

import logging
import ssl
from dataclasses import dataclass, field
from typing import Callable

from .config import LdapSettings

log = logging.getLogger("benchtop.ldap")


@dataclass
class LdapIdentity:
    username: str
    dn: str
    display_name: str
    email: str
    groups: list[str] = field(default_factory=list)
    is_admin: bool | None = None  # None: no admin group configured, keep the stored role


class LdapError(Exception):
    """The directory could not be reached or answered unexpectedly (not a wrong password)."""


def _first(entry, attr: str) -> str:
    if not attr:
        return ""
    try:
        value = entry[attr].value
    except Exception:  # attribute missing on this entry
        return ""
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "")


def _all(entry, attr: str) -> list[str]:
    try:
        value = entry[attr].values
    except Exception:
        return []
    return [str(v) for v in value or []]


def _norm_dn(dn: str) -> str:
    return ",".join(part.strip() for part in dn.lower().split(","))


class LdapAuthenticator:
    def __init__(self, settings: LdapSettings, connection_factory: Callable | None = None):
        self.s = settings
        # Tests pass a factory that returns ldap3 MOCK_SYNC connections.
        self._factory = connection_factory or self._connect

    # ------------------------------------------------------------ connections
    def _server(self):
        from ldap3 import NONE, Server, Tls

        tls = None
        if self.s.url.startswith("ldaps://") or self.s.start_tls:
            tls = Tls(validate=ssl.CERT_REQUIRED if self.s.tls_verify else ssl.CERT_NONE, ca_certs_file=self.s.ca_file or None)
        return Server(self.s.url, use_ssl=self.s.url.startswith("ldaps://"), tls=tls, get_info=NONE, connect_timeout=self.s.timeout_s)

    def _connect(self, user: str | None, password: str | None):
        from ldap3 import Connection

        conn = Connection(self._server(), user=user or None, password=password or None, auto_bind=False,
                          receive_timeout=self.s.timeout_s, raise_exceptions=False, read_only=True)
        if self.s.start_tls and not self.s.url.startswith("ldaps://"):
            conn.open()
            conn.start_tls()
        return conn

    # ------------------------------------------------------------ sign-in
    def authenticate(self, username: str, password: str) -> LdapIdentity | None:
        """The person's identity, or ``None`` for unknown user / wrong password /
        not allowed. Raises ``LdapError`` when the directory itself fails."""
        from ldap3 import SUBTREE
        from ldap3.utils.conv import escape_filter_chars

        username = username.strip()
        # An empty password is an *unauthenticated* bind (RFC 4513 5.1.2): most
        # directories answer it with success. Never treat that as a sign-in.
        if not username or not password:
            return None
        try:
            svc = self._factory(self.s.bind_dn, self.s.bind_password)
            if not svc.bind():
                raise LdapError(f"service bind failed: {svc.result.get('description')}")
            attrs = [a for a in (self.s.username_attr, self.s.display_name_attr, self.s.email_attr, "memberOf") if a]
            flt = self.s.user_filter.replace("{username}", escape_filter_chars(username))
            svc.search(self.s.user_base, flt, SUBTREE, attributes=attrs, size_limit=2)
            entries = list(svc.entries)
            if len(entries) != 1:
                if len(entries) > 1:
                    log.warning("ldap: %d entries match %s; refusing an ambiguous sign-in", len(entries), flt)
                svc.unbind()
                return None
            entry = entries[0]
            dn = entry.entry_dn
            groups = _all(entry, "memberOf")
            if self.s.group_base:
                gflt = self.s.group_filter.replace("{dn}", escape_filter_chars(dn)).replace("{username}", escape_filter_chars(username))
                svc.search(self.s.group_base, gflt, SUBTREE, attributes=[])
                groups += [g.entry_dn for g in svc.entries]
            svc.unbind()

            user_conn = self._factory(dn, password)
            ok = user_conn.bind()
            user_conn.unbind()
            if not ok:
                return None
        except LdapError:
            raise
        except Exception as e:  # socket errors, TLS failures, timeouts
            raise LdapError(f"{type(e).__name__}: {e}") from e

        member = {_norm_dn(g) for g in groups}
        if self.s.required_group and _norm_dn(self.s.required_group) not in member:
            log.info("ldap: %s is not in the required group", username)
            return None
        is_admin = (_norm_dn(self.s.admin_group) in member) if self.s.admin_group else None
        login = (_first(entry, self.s.username_attr) or username).strip().lower()
        return LdapIdentity(
            username=login,
            dn=dn,
            display_name=_first(entry, self.s.display_name_attr) or login,
            email=_first(entry, self.s.email_attr),
            groups=groups,
            is_admin=is_admin,
        )
