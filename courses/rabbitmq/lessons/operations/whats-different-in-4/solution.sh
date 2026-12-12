@sbx1 rabbitmqctl set_policy ha-all '.*' '{"ha-mode":"all"}'
@sbx1 rabbitmqadmin --non-interactive declare queue --name orders --type quorum
@sbx1 rabbitmqadmin --non-interactive declare queue --name orders.dead --type quorum
@sbx1 rabbitmqadmin --non-interactive declare exchange --name dlx --type fanout
@sbx1 rabbitmqadmin --non-interactive declare binding --source dlx --destination-type queue --destination orders.dead --routing-key ''
@sbx1 rabbitmqctl set_policy --apply-to quorum_queues orders-dlx '^orders$' '{"delivery-limit":3,"dead-letter-exchange":"dlx"}'
sleep 2
@sbx1 rabbitmqadmin --non-interactive publish message -k orders -m poison
@sbx1 rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true
@sbx1 rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true
@sbx1 rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true
@sbx1 rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true
@sbx1 rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true
sleep 2
@sbx1 rabbitmqctl list_queues name type messages
