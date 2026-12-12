kafka-topics.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties --describe --topic "$TOPIC_SEEDED"
kafka-console-consumer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties --group "${KAFKA_PREFIX}probe" --topic "$TOPIC_SEEDED" --from-beginning --max-messages 5 --timeout-ms 20000
