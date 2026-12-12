# The billing job: write today's invoices, then read them back as the `billing` group.
# TODO: both steps fail with authorization errors. Find out what this user may touch
# (kafka-acls.sh can list it) and make both steps work.
kafka-console-producer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --topic invoices --reader-property parse.key=true --reader-property key.separator=: < invoices.txt
kafka-console-consumer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --topic invoices --group billing --from-beginning --max-messages 5 --timeout-ms 15000
