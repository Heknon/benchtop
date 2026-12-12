#!/bin/sh
# One Kafka 4.3 node of the lab cluster, configured from the environment. The same
# script starts a node in Compose (mounted into apache/kafka:4.3.2), in the Helm
# chart (from a ConfigMap) and on a laptop without containers (scripts/lab.sh).
#
#   KAFKA_ROLE           controller | broker
#   KAFKA_NODE_ID        controllers 101-103, brokers 1-3
#   KAFKA_VOTERS         controller.quorum.voters, e.g. 101@ctl1:9093,102@ctl2:9093,103@ctl3:9093
#   KAFKA_HOST           the name clients and peers reach this node by (advertised)
#   KAFKA_DATA           log directory (formatted on first start)
#   KAFKA_ADMIN_PASSWORD the SCRAM password of User:admin (bootstrapped at format time)
#   KAFKA_CLUSTER_ID     the cluster id (same on every node)
#   PORT_CONTROLLER, PORT_INTERNAL, PORT_CLIENT, PORT_SSL   listener ports
#   KAFKA_TLS_DIR        holds ca.p12 (the lab CA); the broker signs its own certificate
#   KAFKA_HEAP_OPTS      as for kafka-server-start.sh
#
# Listeners on a broker:
#   INTERNAL  SASL_PLAINTEXT  replication, as User:admin
#   CLIENT    SASL_PLAINTEXT  learners, the scenario, the engine (SCRAM-SHA-512)
#   SSL       SASL_SSL        the same with TLS (kafka-production/connecting-securely)
# Controllers listen on CONTROLLER (PLAINTEXT, reachable from the brokers only).
set -e
KAFKA=${KAFKA_HOME:-/opt/kafka}
: "${KAFKA_ROLE:?}" "${KAFKA_NODE_ID:?}" "${KAFKA_VOTERS:?}" "${KAFKA_DATA:?}"
HOST=${KAFKA_HOST:-$(hostname)}
CLUSTER_ID=${KAFKA_CLUSTER_ID:-MkU3OEVBNTcwNTJENDM2Qk}
ADMIN_PW=${KAFKA_ADMIN_PASSWORD:-admin-secret}
PC=${PORT_CONTROLLER:-9093}; PI=${PORT_INTERNAL:-9091}; PL=${PORT_CLIENT:-9092}; PS=${PORT_SSL:-9094}
TLS=${KAFKA_TLS_DIR:-$(dirname "$0")/tls}
CONF=${KAFKA_CONF:-$KAFKA_DATA.properties}
mkdir -p "$KAFKA_DATA"

common() {
  cat <<CONF
node.id=$KAFKA_NODE_ID
controller.quorum.voters=$KAFKA_VOTERS
controller.listener.names=CONTROLLER
log.dirs=$KAFKA_DATA
authorizer.class.name=org.apache.kafka.metadata.authorizer.StandardAuthorizer
allow.everyone.if.no.acl.found=false
# With eligible leader replicas (on by default in 4.x) the controllers record this as the
# cluster-wide default, from their own config: set it here, not only on the brokers.
min.insync.replicas=2
CONF
}

if [ "$KAFKA_ROLE" = controller ]; then
  { common; cat <<CONF
process.roles=controller
listeners=CONTROLLER://0.0.0.0:$PC
advertised.listeners=CONTROLLER://$HOST:$PC
listener.security.protocol.map=CONTROLLER:PLAINTEXT
# Brokers reach the controllers over PLAINTEXT, so they authenticate as ANONYMOUS.
# The controller port is open to the brokers only (NetworkPolicy, Compose network).
super.users=User:admin;User:ANONYMOUS
CONF
  } > "$CONF"
else
  KS="$KAFKA_DATA/../broker-$KAFKA_NODE_ID.p12"
  if [ ! -f "$KS" ]; then
    # A key pair for this host, signed by the lab CA: clients verify it with ca.pem.
    rm -f "$KS.tmp" "$KS.csr" "$KS.crt"
    keytool -genkeypair -alias broker -keyalg RSA -keysize 2048 -validity 3650 -dname "CN=$HOST" \
      -ext "SAN=dns:$HOST,dns:localhost,ip:127.0.0.1" -keystore "$KS.tmp" -storetype PKCS12 \
      -storepass benchtop-lab -keypass benchtop-lab 2>/dev/null
    keytool -certreq -alias broker -keystore "$KS.tmp" -storepass benchtop-lab -file "$KS.csr" 2>/dev/null
    keytool -gencert -alias ca -keystore "$TLS/ca.p12" -storepass benchtop-lab -infile "$KS.csr" -outfile "$KS.crt" \
      -validity 3650 -ext "SAN=dns:$HOST,dns:localhost,ip:127.0.0.1" -rfc 2>/dev/null
    keytool -importcert -noprompt -alias ca -file "$TLS/ca.pem" -keystore "$KS.tmp" -storepass benchtop-lab 2>/dev/null
    keytool -importcert -noprompt -alias broker -file "$KS.crt" -keystore "$KS.tmp" -storepass benchtop-lab 2>/dev/null
    mv "$KS.tmp" "$KS"; rm -f "$KS.csr" "$KS.crt"
  fi
  { common; cat <<CONF
process.roles=broker
listeners=INTERNAL://0.0.0.0:$PI,CLIENT://0.0.0.0:$PL,SSL://0.0.0.0:$PS
advertised.listeners=INTERNAL://$HOST:$PI,CLIENT://$HOST:$PL,SSL://$HOST:$PS
listener.security.protocol.map=CONTROLLER:PLAINTEXT,INTERNAL:SASL_PLAINTEXT,CLIENT:SASL_PLAINTEXT,SSL:SASL_SSL
inter.broker.listener.name=INTERNAL
sasl.enabled.mechanisms=SCRAM-SHA-512
sasl.mechanism.inter.broker.protocol=SCRAM-SHA-512
listener.name.internal.scram-sha-512.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required username="admin" password="$ADMIN_PW";
listener.name.client.scram-sha-512.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required;
listener.name.ssl.scram-sha-512.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required;
ssl.keystore.type=PKCS12
ssl.keystore.location=$KS
ssl.keystore.password=benchtop-lab
ssl.key.password=benchtop-lab
super.users=User:admin
# The lab's shape: three brokers, every topic replicated three times, two in sync to write.
num.partitions=1
default.replication.factor=3
min.insync.replicas=2
offsets.topic.replication.factor=3
transaction.state.log.replication.factor=3
transaction.state.log.min.isr=2
share.coordinator.state.topic.replication.factor=3
share.coordinator.state.topic.min.isr=2
# A new group starts at once (lessons are short); followers drop out of the ISR after 10 s.
group.initial.rebalance.delay.ms=0
replica.lag.time.max.ms=10000
# Retention and compaction lessons finish in seconds, not hours.
log.retention.check.interval.ms=5000
log.cleaner.backoff.ms=2000
log.segment.delete.delay.ms=1000
# Hanging transactions are aborted by the coordinator after this (default 15 minutes);
# the lab keeps the default so a stuck transaction is visible, and lessons set their own.
transaction.max.timeout.ms=900000
CONF
  } > "$CONF"
fi

if [ ! -f "$KAFKA_DATA/meta.properties" ]; then
  if [ "$KAFKA_ROLE" = controller ]; then
    "$KAFKA/bin/kafka-storage.sh" format -t "$CLUSTER_ID" -c "$CONF" \
      --add-scram "SCRAM-SHA-512=[name=admin,password=$ADMIN_PW]" >/dev/null
  else
    "$KAFKA/bin/kafka-storage.sh" format -t "$CLUSTER_ID" -c "$CONF" >/dev/null
  fi
fi
exec "$KAFKA/bin/kafka-server-start.sh" "$CONF"
