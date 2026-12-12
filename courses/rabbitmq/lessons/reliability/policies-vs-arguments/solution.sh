rabbitmqctl set_policy -p $VHOST --priority 10 --apply-to queues orders-limits "^orders\." '{"dead-letter-exchange":"orders.dlx","max-length":50000,"overflow":"reject-publish"}'
rabbitmqctl delete_queue -p $VHOST orders.legacy
rabbitmqadmin -V $VHOST declare queue name=orders.legacy durable=true
sleep 3
