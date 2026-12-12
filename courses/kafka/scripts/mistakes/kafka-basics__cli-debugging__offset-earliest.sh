# reads partition 1 from earliest instead of offset 7: prints the wrong record
# Connection options every Kafka CLI tool needs on this lab.
CONN="--bootstrap-server $KAFKA_BOOTSTRAP --command-config client.properties"

# 1. How far behind is the group `tracker` on each partition of `shipments`?
DESCRIBE=$(kafka-consumer-groups.sh $CONN --describe --group "$GROUP_TRACKER")
echo "$DESCRIBE"
LAG=$(echo "$DESCRIBE" | awk -v t="$TOPIC_SHIPMENTS" '$2 == t {printf "%s\"%s\": %s", sep, $3, $6; sep=", "}')
echo "{\"lag\": {$LAG}}"

# 2. What is the value of the record at partition 1, offset 7?
VALUE=$(kafka-console-consumer.sh $CONN --topic "$TOPIC_SHIPMENTS" --partition 1 --offset earliest \
  --max-messages 1 --timeout-ms 15000 2>/dev/null)
echo "{\"value\": \"$VALUE\"}"
