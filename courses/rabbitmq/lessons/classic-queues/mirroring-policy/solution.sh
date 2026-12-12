rabbitmqctl set_policy -p $VHOST --apply-to queues ha-orders '^orders\.' '{"ha-mode":"exactly","ha-params":2,"ha-sync-mode":"automatic"}'
sleep 3
