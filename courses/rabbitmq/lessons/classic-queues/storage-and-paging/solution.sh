rabbitmqctl set_policy -p $VHOST --apply-to queues cqv2 '.*' '{"queue-version":2}'
rabbitmqctl set_parameter -p $VHOST shovel move-audit '{"src-uri":"amqp:///$VHOST","src-queue":"audit","dest-uri":"amqp:///$VHOST","dest-queue":"audit.v2","src-delete-after":"queue-length"}'
sleep 8
