rabbitmqadmin -V $VHOST export /tmp/defs.json
rabbitmqadmin -V $VHOST delete exchange name=orders
rabbitmqctl clear_policy -p $VHOST orders-cap
rabbitmqctl list_bindings -p $VHOST
rabbitmqadmin -V $VHOST import /tmp/defs.json
sleep 6
