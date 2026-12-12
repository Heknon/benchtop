rabbitmqctl list_queues -p $VHOST name messages slave_pids synchronised_slave_pids
rabbitmqctl sync_queue -p $VHOST payments
rabbitmqctl sync_queue -p $VHOST refunds
rabbitmqctl sync_queue -p $VHOST ledger
sleep 3
