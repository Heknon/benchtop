# Connection options every Kafka CLI tool needs on this lab.
CONN="--bootstrap-server $KAFKA_BOOTSTRAP --command-config client.properties"

# 1. How far behind is the group `tracker` on each partition of `shipments`?
# TODO: describe the group with kafka-consumer-groups.sh and keep its output here.
DESCRIBE=""
echo "$DESCRIBE"
# Picks the PARTITION and LAG columns of the rows for your topic.
LAG=$(echo "$DESCRIBE" | awk -v t="$TOPIC_SHIPMENTS" '$2 == t {printf "%s\"%s\": %s", sep, $3, $6; sep=", "}')
echo "{\"lag\": {$LAG}}"

# 2. What is the value of the record at partition 1, offset 7?
# TODO: read exactly that record with kafka-console-consumer.sh.
VALUE=""
echo "{\"value\": \"$VALUE\"}"
