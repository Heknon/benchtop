# Air-gapped operation

"Air-gapped" means **no public internet**, not "no resources". Most
air-gapped networks have their own: Sourcegraph, an internal docs site or
wiki, internal Git, an artifact repository (Artifactory, Nexus) that mirrors
PyPI, npm and Go modules, and an internal image registry. Use them.

Two things are separate:

- **Building the course** (the model following this skill) may use any source
  phase 0 found reachable: the public internet when online, the internal
  resources when air-gapped, only the disk when neither.
- **Running the course** (learners) needs no public internet, ever. Images,
  packages, fonts and plugins are baked in or pulled from the deployment's
  internal registry.

## Building the course

The skill is self-contained: phases, references, templates and tools are all
in this folder, and the tools use only the Python standard library. It needs
no network to run; more sources make the research better.

1. **Start with phase 0.** `tools/preflight.py --online --resource name=url`
   lists what is installed and what answers: the public internet, each
   internal resource, and the package mirrors the environment configures.
   Plan only with what it lists.
2. **Research with what is reachable.**

   | Situation | Research sources |
   |---|---|
   | online | web search, vendor docs and release notes, the project's issue tracker, forums, plus anything internal |
   | air-gapped, with resources | Sourcegraph (the target's code, and every internal repo that configures or calls it), the internal docs site or wiki, runbooks, postmortems, tickets, MCP connectors in the session |
   | nothing reachable | the target's git history, changelog, tests, docs folder and code comments (see phase 1) |

   Whatever the source, it is a lead: claims are confirmed against the
   installed target (phase 1, step 6), and every concept cites at least one
   file in the target. Code you find in Sourcegraph or internal Git is cloned
   into `target/` so citations resolve locally.
3. **Install only from a listed source,** pinned:

   | Source | Command |
   |---|---|
   | a wheelhouse folder | `pip install --no-index --find-links wheelhouse/ -r requirements.txt` |
   | an internal PyPI mirror (in `pip.conf` or `PIP_INDEX_URL`) | `pip install -r requirements.txt` (the mirror is already configured) |
   | an internal npm registry (in `.npmrc`) or the Bun/npm cache | `bun install --frozen-lockfile` / `npm ci` (add `--offline` for the cache alone) |
   | an internal image registry | `docker pull <registry>/<image>@<digest>` |
   | loaded images | `docker compose up -d --no-build` or `docker build --pull=false` |
   | a saved image archive | `docker load < images.tar.gz` |
   | an internal Go proxy (`GOPROXY`) or the module cache | `go build ./...` / `GOFLAGS=-mod=mod GOPROXY=off go build ./...` |
   | the public internet (online only) | the usual commands, pinned; then check the deployment's internal registry can serve the same versions |

4. **Screenshots.** `tools/screenshots.py` uses a locally installed
   Playwright (Python or Node) or a Chromium binary, with Chrome's update and
   telemetry traffic switched off. It never downloads a browser.
5. **When something is in no listed source,** pick an available alternative
   (SQLite instead of Postgres, subprocesses instead of containers, the
   Chromium fallback instead of Playwright) and write the trade-off in
   `environment.md` and the verification report. Don't stop.

## Running the course offline

1. **Pin everything:** language packages (lock files or `==` pins), container
   images (exact tags or digests), tools (exact versions), and plugins.
2. **Nothing from a CDN:** fonts are self-hosted (for example `@fontsource/*`), and
   JavaScript and CSS are bundled. Editor language support is bundled, never
   lazy-loaded from the network.
3. **Images contain their dependencies:** learner-code runtimes (SDKs and
   instrumentation packages) and helper binaries (for example a purpose-built
   OpenTelemetry Collector) are baked into the image at build time.
4. **Third-party UI plugins** (for example Grafana data sources) are vendored as
   archives and mounted, or baked into an image, not downloaded at start-up.
   If you can't vendor one, document the fallback (another UI that ships with
   the backend).
5. **No phone-home:** disable analytics, update checks and news feeds in bundled
   tools (Grafana: `GF_ANALYTICS_REPORTING_ENABLED=false`,
   `GF_NEWS_NEWS_FEED_ENABLED=false`; Kibana: `TELEMETRY_OPTIN=false`).
6. **Corporate proxies:** builds accept an optional CA bundle as a build
   secret, applied to every package manager (pip `PIP_CERT`, Node/Bun
   `NODE_EXTRA_CA_CERTS`, Go `SSL_CERT_FILE`). Without the secret, the build is unchanged.

## Shipping an offline bundle

```bash
# on a connected machine
docker compose build
docker compose config --images | sort -u > images.txt
docker save $(cat images.txt) | gzip > course-images.tar.gz
pip download -r server/requirements.txt -d wheelhouse/      # for non-container installs
bun install --frozen-lockfile                                 # populates the cache for offline installs

# on the air-gapped machine
docker load < course-images.tar.gz
docker compose up -d --no-build
```

For OpenShift, push the saved images to the internal registry and set the
Benchtop chart's `global.imageRegistry` (`deploy/helm/benchtop`). Images that
the chart runs must work under an arbitrary UID with no network: dependencies
baked in, writable paths owned by group 0.

## Verify it

Scripts and tools: run them in a network namespace with no interfaces. A
script that starts a local server needs loopback up first; `tools/lo_up.py`
does that without the `ip` command:

```bash
unshare -rn bash -c 'python3 <skill>/tools/lo_up.py && python3 courses/<course>/scripts/test_lessons.py'
```

The stack:

1. Start the stack.
2. Block outbound traffic: run the stack on an internal-only network
   (`networks: {default: {internal: true}}` in a Compose override) or use a
   firewall rule.
3. Reload the UI with the browser's network logging on: no external requests.
4. Run a code lesson, a query lesson and an experiment.
5. Record the result in the verification report.
