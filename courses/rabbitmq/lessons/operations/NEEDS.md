# Platform needs found while writing the operations pack

## 1. `lab upgrade <node> <image>` (blocks: rolling-upgrade)
rolling-upgrade needs to replace a sandbox node's image while keeping its
data directory, like a package upgrade on a VM. Today sandbox containers
have no volumes and NODE_OPS (controller.py:33) has no upgrade op, so
`lab upgrade sbx3 rabbitmq:3.13-management` returns "Unknown operation
upgrade". Suggested: give each sandbox node a named volume for
/var/lib/rabbitmq, and add an `upgrade` op that stops the container,
recreates it from the new image with the same name/hostname/network/volume
and starts it. Also allow `upgrade` in workspaces._lab_verb.
The lesson is written to that interface and its starting state (mixed
3.13/3.13/3.12 cluster via `images`) is verified live; its test fails
until the verb exists.

## 2. Queue/policy state in sandbox snapshots
Sandbox snapshots carry only node info (workspaces.sandbox_nodes), so
lessons can't use queue/policy/binding checks on a sandbox. memory-breakdown,
drain-and-restart and whats-different-in-4 grade queue state through
console `output_regex` or node checks instead. Suggested: point a Broker at
the sandbox's sbx1 management API (rmqlab-sbx-<sid>-sbx1:15672) and include
its queues/policies/bindings in the snapshot.

## 3. File-descriptor limits for sandbox nodes (file-descriptors is a quiz)
SandboxRequest has no `ulimits`, so a node can't be started with a low
`nofile`. With `ulimits: {nofile: 1024}` (docker Ulimit) the lesson could
be a task: exhaust sockets with a connection storm, read the limit in
`status`, see accepts fail. Written as a quiz for now; the lesson says so.

## 4. `type: probe` checks never get data
api.py:993 asks for `drills.probe_result`, which doesn't exist, so a probe
check stays pending. drain-and-restart would ideally grade "no failed
publishes during the restart" with it; it uses console/node checks instead.
