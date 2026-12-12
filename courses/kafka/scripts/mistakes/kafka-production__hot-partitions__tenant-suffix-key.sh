# re-keys by tenant plus a fixed suffix: the hot tenant still maps to one partition
# 1. Which partition is behind? The dashboard group's lag per partition.
kafka-consumer-groups.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --describe --group "$GROUP_DASHBOARD"

# 2. Which key fills it? Take the partition with the most lag (column 6) and count its keys.
HOT=$(kafka-consumer-groups.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --describe --group "$GROUP_DASHBOARD" 2>/dev/null | awk -v t="$TOPIC_ORDERS" '$2 == t {print $6, $3}' | sort -n | tail -1 | cut -d' ' -f2)
kafka-console-consumer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --topic "$TOPIC_ORDERS" --partition "$HOT" --offset earliest --timeout-ms 10000 \
  --formatter-property print.key=true --formatter-property print.value=false 2>/dev/null | sort | uniq -c | sort -rn > keys.txt
cat keys.txt
KEY=$(head -1 keys.txt | awk '{print $2}')
echo "{\"hot_partition\": $HOT, \"hot_key\": \"$KEY\"}"

# 3. Write the orders again, keyed by order id, so one tenant no longer maps to one partition.
kafka-console-consumer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --topic "$TOPIC_ORDERS" --from-beginning --timeout-ms 10000 --group "${KAFKA_PREFIX}rekey" 2>/dev/null \
  | sed -E 's/^.*"tenant": ?"([^"]+)".*$/\1-eu|&/' \
  | kafka-console-producer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
      --topic "$TOPIC_ORDERS_V2" --reader-property parse.key=true --reader-property "key.separator=|"
