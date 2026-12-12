# Reset the payments group to the first orders written at 00:02:30 UTC on 2026-01-01.
GROUP="${KAFKA_PREFIX}payments"
CG="kafka-consumer-groups.sh --bootstrap-server $KAFKA_BOOTSTRAP --command-config client.properties"

# A reset is refused while the group has members: wait until the last one has left.
for i in $(seq 1 30); do
  state=$($CG --describe --group "$GROUP" --state 2>/dev/null | awk -v g="$GROUP" '$1 == g { print $(NF-1) }')
  echo "group state: $state"
  [ "$state" = "Empty" ] && break
  sleep 2
done

# Look first (--dry-run is the default), then apply.
$CG --reset-offsets --group "$GROUP" --topic "$TOPIC_ORDERS" --to-datetime 2026-01-01T00:02:30.000Z --dry-run
$CG --reset-offsets --group "$GROUP" --topic "$TOPIC_ORDERS" --to-datetime 2026-01-01T00:02:30.000Z --execute
