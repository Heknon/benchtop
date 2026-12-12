rabbitmqadmin -V $VHOST declare queue name=orders.q queue_type=quorum durable=true
rabbitmqadmin -V $VHOST declare binding source=orders destination=orders.q routing_key=order
rabbitmqadmin -V $VHOST delete binding source=orders destination_type=queue destination=orders properties_key=order
rabbitmqctl set_parameter -p $VHOST shovel drain-orders '{"src-uri":"amqp:///$VHOST","src-queue":"orders","dest-uri":"amqp:///$VHOST","dest-queue":"orders.q","src-delete-after":"queue-length"}'
sleep 15
rabbitmqctl list_queues -p $VHOST name type messages
