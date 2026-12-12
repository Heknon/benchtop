kafka-acls.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties --add --allow-principal "User:${KAFKA_USERNAME}-probe" --operation Write --topic "${KAFKA_PREFIX}" --resource-pattern-type prefixed
echo "exit $?"
kafka-acls.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties --list --topic "${KAFKA_PREFIX}" --resource-pattern-type prefixed
