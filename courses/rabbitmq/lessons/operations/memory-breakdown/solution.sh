@sbx1 rabbitmq-diagnostics memory_breakdown --unit MB
@sbx1 rabbitmqctl set_policy --apply-to queues expire-replies '^reply\.' '{"expires":1000}'
sleep 45
