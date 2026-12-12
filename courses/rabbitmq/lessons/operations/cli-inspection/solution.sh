rabbitmqctl list_queues -p $VHOST name messages consumers
rabbitmqctl list_bindings -p $VHOST source_name destination_name routing_key
rabbitmqctl purge_queue -p $VHOST export.2023
sleep 6
