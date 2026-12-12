@sbx2 rabbitmq-diagnostics check_if_node_is_mirror_sync_critical
@sbx2 rabbitmqctl sync_queue orders
sleep 3
@sbx2 rabbitmq-diagnostics check_if_node_is_mirror_sync_critical
@sbx2 rabbitmq-upgrade drain
@sbx1 lab restart sbx2
sleep 25
@sbx1 rabbitmqctl list_queues name pid slave_pids synchronised_slave_pids messages
@sbx1 rabbitmqctl sync_queue orders
sleep 3
