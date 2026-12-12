# Reset the payments group to the first orders written at 00:02:30 UTC on 2026-01-01.
GROUP="${KAFKA_PREFIX}payments"
CG="kafka-consumer-groups.sh --bootstrap-server $KAFKA_BOOTSTRAP --command-config client.properties"

# TODO: the reset is refused while the group still has members; wait until it has none.

$CG --reset-offsets --group "$GROUP" --topic "$TOPIC_ORDERS" --to-datetime 2026-01-01T00:02:30.000Z --execute
