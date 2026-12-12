# What may this user touch? Listing ACLs needs only DESCRIBE on the cluster.
kafka-acls.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --list --principal "User:$KAFKA_USERNAME"

# The billing job: write today's invoices, then read them back as the `billing` group,
# with the names this user's prefixed ACLs cover.
kafka-console-producer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --topic "$TOPIC_INVOICES" --reader-property parse.key=true --reader-property key.separator=: < invoices.txt
kafka-console-consumer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --topic "$TOPIC_INVOICES" --group "$GROUP_BILLING" --from-beginning --max-messages 5 --timeout-ms 15000
