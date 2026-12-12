# Sign-in and user state

Benchtop keeps each person's progress, which path they follow, their code drafts
and their run history. It stores them in PostgreSQL (`BENCHTOP_DATABASE_URL`), or in
memory when no database is configured (fine for one person, lost on restart).

## Modes: `BENCHTOP_AUTH`

| Mode | Who signs in | Use it for |
|---|---|---|
| `auto` (default) | `ldap` when `BENCHTOP_LDAP_URL` is set, otherwise `accounts` | most deployments |
| `ldap` | directory accounts (LDAP or Active Directory); local accounts too unless disabled | a team with a directory |
| `accounts` | usernames and passwords stored by Benchtop | a team without a directory |
| `open` | nobody: everyone is the built-in `local` user | your own machine |

In `accounts` mode, `BENCHTOP_SIGNUP=open` lets people create their own account.
With `closed`, an admin creates accounts on the People page. The first account,
or `BENCHTOP_ADMIN_USERNAME`/`BENCHTOP_ADMIN_PASSWORD`, becomes an admin.

## LDAP

Benchtop binds with a service account, finds the person's entry, then binds as them
with the password they typed. The directory keeps the password; Benchtop keeps a
profile (username, display name, email, role) with their progress.

| Variable | Default | |
|---|---|---|
| `BENCHTOP_LDAP_URL` | | `ldaps://ldap.example.com:636` or `ldap://...:389` |
| `BENCHTOP_LDAP_START_TLS` | `false` | upgrade an `ldap://` connection |
| `BENCHTOP_LDAP_TLS_VERIFY` | `true` | verify the server certificate |
| `BENCHTOP_LDAP_CA_FILE` | | your CA bundle (mount it from a Secret or ConfigMap) |
| `BENCHTOP_LDAP_BIND_DN` / `_BIND_PASSWORD` | | the service account; empty searches anonymously |
| `BENCHTOP_LDAP_USER_BASE` | | where people are, e.g. `ou=people,dc=example,dc=com` (required) |
| `BENCHTOP_LDAP_USER_FILTER` | `(uid={username})` | AD: `(sAMAccountName={username})` |
| `BENCHTOP_LDAP_USERNAME_ATTR` / `_DISPLAY_NAME_ATTR` / `_EMAIL_ATTR` | `uid` / `cn` / `mail` | |
| `BENCHTOP_LDAP_GROUP_BASE` | | search groups here; empty uses the entry's `memberOf` |
| `BENCHTOP_LDAP_GROUP_FILTER` | `(\|(member={dn})(uniqueMember={dn})(memberUid={username}))` | |
| `BENCHTOP_LDAP_ADMIN_GROUP` | | group **DN** whose members are admins (checked at every sign-in) |
| `BENCHTOP_LDAP_REQUIRED_GROUP` | | group **DN**; only its members may sign in |
| `BENCHTOP_LDAP_ALLOW_LOCAL` | `true` | local accounts (e.g. the bootstrap admin) still work |
| `BENCHTOP_LDAP_LINK_LOCAL` | `false` | a directory user takes over a local account with the same name (migration) |
| `BENCHTOP_LDAP_LABEL` | `Sign in with your directory account` | text on the sign-in form |
| `BENCHTOP_LDAP_TIMEOUT` | `8` | seconds |

`{username}` is escaped before it goes into a filter, so a login name can't change
the query. If the directory is unreachable, sign-in answers 503 and local accounts
still work. Directory users have no password in Benchtop, so the People page offers
no password reset for them. Admins can still remove them.

Active Directory example:

```sh
BENCHTOP_AUTH=ldap
BENCHTOP_LDAP_URL=ldaps://dc1.corp.example.com:636
BENCHTOP_LDAP_BIND_DN=CN=benchtop-svc,OU=Service Accounts,DC=corp,DC=example,DC=com
BENCHTOP_LDAP_BIND_PASSWORD=...           # from a Secret
BENCHTOP_LDAP_USER_BASE=DC=corp,DC=example,DC=com
BENCHTOP_LDAP_USER_FILTER=(sAMAccountName={username})
BENCHTOP_LDAP_USERNAME_ATTR=sAMAccountName
BENCHTOP_LDAP_DISPLAY_NAME_ATTR=displayName
BENCHTOP_LDAP_ADMIN_GROUP=CN=benchtop-admins,OU=Groups,DC=corp,DC=example,DC=com
BENCHTOP_LDAP_REQUIRED_GROUP=CN=engineering,OU=Groups,DC=corp,DC=example,DC=com
```

On OpenShift, set these through the chart's `auth.ldap` values (see the chart README).

## Several people, one deployment

- Runs are per user: one active run each (429 otherwise), and RabbitMQ runs and
  workspaces get their own vhost.
- Scenario faults are shared, so they expire (`BENCHTOP_FAULT_TTL`, 15 min by default).
  `BENCHTOP_SCENARIO_CONTROL=admins` lets only admins inject them.
- Sandboxed RabbitMQ clusters are capped (`BENCHTOP_RABBITMQ_MAX_SANDBOXES`) and
  removed after `BENCHTOP_RABBITMQ_SANDBOX_IDLE` seconds idle.
