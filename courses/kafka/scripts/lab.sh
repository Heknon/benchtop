#!/bin/sh
# The course's lab without containers, for writing lessons and running the
# verification suites on one machine: three KRaft controllers, three brokers
# (deploy/kafka/node.sh, the same script the containers run), a Connect worker,
# Apicurio Registry and VictoriaMetrics. Needs Java 21 and target/ (scripts/extract-target.sh);
# Apicurio and VictoriaMetrics are fetched into $LAB/opt on first use (pinned, checksummed).
#
#   scripts/lab.sh up                 start everything (idempotent)
#   scripts/lab.sh kafka              only the six Kafka nodes
#   scripts/lab.sh kill <broker 1-3>  SIGKILL one broker (a crash)
#   scripts/lab.sh start <broker 1-3> start it again
#   scripts/lab.sh status             what is running
#   scripts/lab.sh down               stop everything and delete the data
#
# Ports: brokers CLIENT 19091-19093 (SASL_PLAINTEXT), SSL 19291-19293 (SASL_SSL),
# INTERNAL 19191-19193; controllers 19391-19393; Connect 18083; registry 18081;
# VictoriaMetrics 18428. The admin user is admin / admin-secret.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
COURSE=$(cd "$HERE/.." && pwd)
export KAFKA_HOME=${KAFKA_HOME:-$COURSE/target/kafka_2.13-4.3.2}
LAB=${KAFKA_LAB:-/tmp/kafka-course-lab}
VOTERS="101@localhost:19391,102@localhost:19392,103@localhost:19393"
BOOT=localhost:19091,localhost:19092,localhost:19093
APICURIO=3.4.0
APICURIO_SHA1=72058545937794d9c1b2e674b175be575b32788a
VM=v1.106.1
mkdir -p "$LAB/opt" "$LAB/pids" "$LAB/logs" "$LAB/connect-files"

running() { [ -f "$LAB/pids/$1" ] && p=$(cat "$LAB/pids/$1") && kill -0 "$p" 2>/dev/null && ! grep -q "^State:.*Z" "/proc/$p/status" 2>/dev/null; }

node() {  # $1 = controller|broker, $2 = 1..3
  name=$1$2
  running "$name" && return 0
  if [ "$1" = controller ]; then id=$((100 + $2)); else id=$2; fi
  KAFKA_ROLE=$1 KAFKA_NODE_ID=$id KAFKA_VOTERS=$VOTERS KAFKA_HOST=localhost \
  KAFKA_DATA="$LAB/data/$name" KAFKA_TLS_DIR="$COURSE/deploy/kafka/tls" \
  PORT_CONTROLLER=$((19390 + $2)) PORT_INTERNAL=$((19190 + $2)) PORT_CLIENT=$((19090 + $2)) PORT_SSL=$((19290 + $2)) \
  KAFKA_HEAP_OPTS="-Xmx320m -Xms96m" LOG_DIR="$LAB/logs/$name" \
    nohup sh "$COURSE/deploy/kafka/node.sh" >"$LAB/logs/$name.out" 2>&1 &
  echo $! > "$LAB/pids/$name"
}

admin_props() {
  cat > "$LAB/admin.properties" <<P
security.protocol=SASL_PLAINTEXT
sasl.mechanism=SCRAM-SHA-512
sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required username="admin" password="admin-secret";
P
}

wait_kafka() {
  admin_props
  for i in $(seq 90); do
    n=$("$KAFKA_HOME/bin/kafka-broker-api-versions.sh" --bootstrap-server $BOOT --command-config "$LAB/admin.properties" 2>/dev/null | grep -c "^localhost" || true)
    [ "$n" -ge 3 ] && echo "kafka up: $BOOT" && return 0
    sleep 1
  done
  echo "kafka did not come up; see $LAB/logs" >&2; return 1
}

kafka() {
  for n in 1 2 3; do node controller $n; done
  for n in 1 2 3; do node broker $n; done
  wait_kafka
}

connect() {
  running connect && return 0
  sed "s#@LAB@#$LAB#g; s#@KAFKA@#$KAFKA_HOME#g; s#@BOOT@#$BOOT#g; s#@HOST@#localhost#g" "$COURSE/deploy/connect/worker.properties" > "$LAB/connect.properties"
  KAFKA_HEAP_OPTS="-Xmx384m" LOG_DIR="$LAB/logs/connect" \
    nohup "$KAFKA_HOME/bin/connect-distributed.sh" "$LAB/connect.properties" >"$LAB/logs/connect.out" 2>&1 &
  echo $! > "$LAB/pids/connect"
  for i in $(seq 90); do curl -sf localhost:18083/connector-plugins >/dev/null && echo "connect up: http://localhost:18083" && return 0; sleep 1; done
  echo "connect did not come up" >&2; return 1
}

registry() {
  running registry && return 0
  if [ ! -f "$LAB/opt/apicurio/quarkus-run.jar" ]; then
    curl -sfL -o "$LAB/opt/apicurio.tar.gz" "https://repo1.maven.org/maven2/io/apicurio/apicurio-registry-app/$APICURIO/apicurio-registry-app-$APICURIO-all.tar.gz"
    echo "$APICURIO_SHA1  $LAB/opt/apicurio.tar.gz" | sha1sum -c - >/dev/null
    mkdir -p "$LAB/opt/apicurio" && tar xzf "$LAB/opt/apicurio.tar.gz" -C "$LAB/opt/apicurio"
  fi
  # Same settings as the container (deploy/registry/registry.env): in-memory storage,
  # the Confluent-compatible API at /apis/ccompat/v7, backward compatibility by default.
  set -a; . "$COURSE/deploy/registry/registry.env"; set +a
  QUARKUS_HTTP_PORT=18081 nohup java -Xmx384m -jar "$LAB/opt/apicurio/quarkus-run.jar" >"$LAB/logs/registry.out" 2>&1 &
  echo $! > "$LAB/pids/registry"
  for i in $(seq 90); do curl -sf localhost:18081/apis/ccompat/v7/subjects >/dev/null && echo "registry up: http://localhost:18081/apis/ccompat/v7" && return 0; sleep 1; done
  echo "registry did not come up" >&2; return 1
}

vm() {
  running vm && return 0
  if [ ! -x "$LAB/opt/victoria-metrics-prod" ]; then
    curl -sfL "https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/$VM/victoria-metrics-linux-amd64-$VM.tar.gz" | tar xz -C "$LAB/opt"
  fi
  sed "s#benchtop:8000#${BENCHTOP_API:-localhost:8000}#g; s#kafka-orders:8090#${ORDERS_HOST:-localhost:8090}#g" "$COURSE/deploy/victoriametrics/scrape.yaml" > "$LAB/scrape.yaml"
  nohup "$LAB/opt/victoria-metrics-prod" -httpListenAddr=:18428 -storageDataPath="$LAB/data/vm" -retentionPeriod=2d \
    -search.latencyOffset=1s -promscrape.config="$LAB/scrape.yaml" >"$LAB/logs/vm.out" 2>&1 &
  echo $! > "$LAB/pids/vm"
  echo "victoriametrics up: http://localhost:18428"
}

case "$1" in
  up)     kafka; connect; registry; vm ;;
  kafka)  kafka ;;
  connect) connect ;;
  registry) registry ;;
  vm)     vm ;;
  kill)   kill -9 "$(cat "$LAB/pids/broker$2")" && echo "broker $2 killed" ;;
  start)  node broker "$2"; echo "broker $2 starting" ;;
  status) for p in "$LAB"/pids/*; do n=$(basename "$p"); if running "$n"; then echo "$n up"; else echo "$n down"; fi; done ;;
  down)   for p in "$LAB"/pids/*; do [ -f "$p" ] && kill -9 "$(cat "$p")" 2>/dev/null || true; done
          rm -rf "$LAB/data" "$LAB/pids" "$LAB/logs" "$LAB/connect-files"; echo "lab down" ;;
  *)      echo "usage: $0 up|kafka|connect|registry|vm|kill N|start N|status|down"; exit 2 ;;
esac
