#!/bin/sh
# Start (or stop) a three-node Kafka cluster in KRaft combined mode, no containers,
# for the evidence scripts in docs/evidence/. Needs Java 17+ and the install that
# scripts/extract-target.sh puts in target/.
#   scripts/local-cluster.sh up                start nodes 1-3 (brokers on 19092-19094)
#   scripts/local-cluster.sh stop <node-id>    kill one node (SIGKILL), to simulate a crash
#   scripts/local-cluster.sh start <node-id>   start one node again
#   scripts/local-cluster.sh down              stop every node and delete the data
# KAFKA_LAB_DATA (default /tmp/kafka-lab) holds the data, logs and pid files.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
KAFKA=${KAFKA_HOME:-$HERE/../target/kafka_2.13-4.3.2}
DATA=${KAFKA_LAB_DATA:-/tmp/kafka-lab}
CLUSTER_ID=${KAFKA_LAB_CLUSTER_ID:-MkU3OEVBNTcwNTJENDM2Qk}
VOTERS="1@localhost:19193,2@localhost:19194,3@localhost:19195"

conf() {  # $1 = node id
  n=$1; b=$((19091 + n)); c=$((19192 + n))
  cat <<CONF
process.roles=broker,controller
node.id=$n
controller.quorum.voters=$VOTERS
listeners=PLAINTEXT://localhost:$b,CONTROLLER://localhost:$c
advertised.listeners=PLAINTEXT://localhost:$b
inter.broker.listener.name=PLAINTEXT
controller.listener.names=CONTROLLER
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
log.dirs=$DATA/node$n
num.partitions=1
default.replication.factor=3
min.insync.replicas=2
offsets.topic.replication.factor=3
transaction.state.log.replication.factor=3
transaction.state.log.min.isr=2
share.coordinator.state.topic.replication.factor=3
share.coordinator.state.topic.min.isr=2
group.initial.rebalance.delay.ms=0
replica.lag.time.max.ms=10000
CONF
}

start_node() {
  n=$1; mkdir -p "$DATA"; conf "$n" > "$DATA/node$n.properties"
  if [ ! -f "$DATA/node$n/meta.properties" ]; then
    "$KAFKA/bin/kafka-storage.sh" format -t "$CLUSTER_ID" -c "$DATA/node$n.properties" >/dev/null
  fi
  KAFKA_HEAP_OPTS="-Xmx384m -Xms128m" LOG_DIR="$DATA/logs$n" \
    nohup "$KAFKA/bin/kafka-server-start.sh" "$DATA/node$n.properties" >"$DATA/node$n.out" 2>&1 &
  echo $! > "$DATA/node$n.pid"
}

case "$1" in
  up)    for n in 1 2 3; do start_node $n; done
         for i in $(seq 60); do
           "$KAFKA/bin/kafka-metadata-quorum.sh" --bootstrap-server localhost:19092 describe --status >/dev/null 2>&1 && break; sleep 1
         done
         echo "cluster up: localhost:19092,localhost:19093,localhost:19094" ;;
  stop)  kill -9 "$(cat "$DATA/node$2.pid")" && echo "node $2 killed" ;;
  start) start_node "$2"; echo "node $2 started" ;;
  down)  for n in 1 2 3; do [ -f "$DATA/node$n.pid" ] && kill -9 "$(cat "$DATA/node$n.pid")" 2>/dev/null || true; done
         rm -rf "$DATA"; echo "cluster down" ;;
  *)     echo "usage: $0 up|stop N|start N|down"; exit 2 ;;
esac
