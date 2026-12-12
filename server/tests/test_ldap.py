"""LDAP sign-in against an in-memory ldap3 directory (MOCK_SYNC)."""

import pytest
from ldap3 import MOCK_SYNC, OFFLINE_SLAPD_2_4, Connection, Server

from benchtop.config import LdapSettings
from benchtop.ldap_auth import LdapAuthenticator, LdapError

BASE = "ou=people,dc=example,dc=org"
GROUPS = "ou=groups,dc=example,dc=org"
SVC = "cn=benchtop,dc=example,dc=org"


def directory():
    server = Server("mock", get_info=OFFLINE_SLAPD_2_4)
    seed = Connection(server, client_strategy=MOCK_SYNC)
    seed.strategy.add_entry(SVC, {"userPassword": "svc-secret", "objectClass": "person", "cn": "benchtop"})
    seed.strategy.add_entry(f"uid=ada,{BASE}", {"uid": "ada", "cn": "Ada Lovelace", "mail": "ada@example.org", "userPassword": "engine",
                                                "objectClass": "inetOrgPerson", "memberOf": [f"cn=learners,{GROUPS}", f"cn=benchtop-admins,{GROUPS}"]})
    seed.strategy.add_entry(f"uid=bob,{BASE}", {"uid": "bob", "cn": "Bob", "mail": "bob@example.org", "userPassword": "builder",
                                                "objectClass": "inetOrgPerson", "memberOf": [f"cn=learners,{GROUPS}"]})
    seed.strategy.add_entry(f"uid=eve,{BASE}", {"uid": "eve", "cn": "Eve", "userPassword": "outsider", "objectClass": "inetOrgPerson"})

    # All connections of one Server share the mock DIT.
    return lambda user, password: Connection(server, user=user, password=password, client_strategy=MOCK_SYNC)


def settings(**kw) -> LdapSettings:
    s = LdapSettings()
    s.url, s.bind_dn, s.bind_password, s.user_base = "ldap://mock", SVC, "svc-secret", BASE
    s.required_group = f"cn=learners,{GROUPS}"
    s.admin_group = f"cn=benchtop-admins,{GROUPS}"
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_authenticates_and_maps_groups():
    auth = LdapAuthenticator(settings(), directory())
    ada = auth.authenticate("Ada", "engine")
    assert ada and ada.username == "ada" and ada.display_name == "Ada Lovelace" and ada.email == "ada@example.org" and ada.is_admin is True
    bob = auth.authenticate("bob", "builder")
    assert bob and bob.is_admin is False


def test_rejects_wrong_password_unknown_user_and_empty_password():
    auth = LdapAuthenticator(settings(), directory())
    assert auth.authenticate("ada", "wrong") is None
    assert auth.authenticate("nobody", "x") is None
    assert auth.authenticate("ada", "") is None  # an unauthenticated bind must never count as a sign-in


def test_required_group():
    auth = LdapAuthenticator(settings(), directory())
    assert auth.authenticate("eve", "outsider") is None
    assert LdapAuthenticator(settings(required_group=""), directory()).authenticate("eve", "outsider") is not None


def test_filter_injection_is_escaped():
    auth = LdapAuthenticator(settings(), directory())
    assert auth.authenticate("*", "engine") is None
    assert auth.authenticate("ada)(uid=*", "engine") is None


def test_service_bind_failure_is_a_directory_error():
    with pytest.raises(LdapError):
        LdapAuthenticator(settings(bind_password="nope"), directory()).authenticate("ada", "engine")


@pytest.fixture
def ldap_client(make_client):
    def make(**env):
        c = make_client(BENCHTOP_AUTH="ldap", BENCHTOP_LDAP_URL="ldap://mock", BENCHTOP_LDAP_USER_BASE=BASE,
                        BENCHTOP_LDAP_BIND_DN=SVC, BENCHTOP_LDAP_BIND_PASSWORD="svc-secret",
                        BENCHTOP_LDAP_REQUIRED_GROUP=f"cn=learners,{GROUPS}", BENCHTOP_LDAP_ADMIN_GROUP=f"cn=benchtop-admins,{GROUPS}", **env)
        c.app.state.ldap = LdapAuthenticator(c.app.state.settings.ldap, directory())
        return c

    return make


def test_auto_mode_picks_ldap_when_configured(make_client):
    c = make_client(BENCHTOP_AUTH="auto", BENCHTOP_LDAP_URL="ldap://mock", BENCHTOP_LDAP_USER_BASE=BASE)
    assert c.get("/api/me").json()["auth"] == "ldap"
    assert make_client(BENCHTOP_AUTH="auto").get("/api/me").json()["auth"] == "accounts"


def test_ldap_sign_in_through_the_api(ldap_client):
    c = ldap_client()
    me = c.get("/api/me").json()
    assert me["auth"] == "ldap" and me["signup"] is False and me["ldap"]
    assert c.post("/api/auth/signup", json={"username": "zed", "password": "longenough"}).status_code in (400, 403)
    assert c.post("/api/auth/login", json={"username": "bob", "password": "nope"}).status_code == 401
    r = c.post("/api/auth/login", json={"username": "bob", "password": "builder"})
    assert r.status_code == 200
    user = r.json()["user"]
    assert user["source"] == "ldap" and user["role"] == "learner" and user["email"] == "bob@example.org"
    # User state lives in Benchtop's database, keyed by the directory username.
    c.put("/api/progress", json={"lessons": ["amqp/first-message"], "state": "done"})
    assert c.put("/api/progress/path", json={"course": "rabbitmq", "path": "app-dev-new"}).status_code == 200
    p = c.get("/api/progress").json()
    assert "amqp/first-message" in p["completed"] and p["paths"] == {"rabbitmq": "app-dev-new"}
    c.post("/api/auth/logout")
    assert c.post("/api/auth/login", json={"username": "ada", "password": "engine"}).json()["user"]["role"] == "admin"
    assert c.get("/api/admin/users").status_code == 200


def test_local_fallback_when_directory_is_down(ldap_client):
    c = ldap_client(BENCHTOP_ADMIN_USERNAME="root", BENCHTOP_ADMIN_PASSWORD="rootrootroot")
    c.app.state.ldap = LdapAuthenticator(c.app.state.settings.ldap, lambda u, p: (_ for _ in ()).throw(OSError("connection refused")))
    assert c.post("/api/auth/login", json={"username": "root", "password": "rootrootroot"}).status_code == 200
    c.post("/api/auth/logout")
    assert c.post("/api/auth/login", json={"username": "bob", "password": "builder"}).status_code == 503
