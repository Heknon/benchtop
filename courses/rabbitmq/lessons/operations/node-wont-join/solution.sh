@sbx3 rabbitmqctl stop_app
@sbx3 rabbitmqctl join_cluster rabbit@sbx1
@sbx3 lab restart sbx3
sleep 15
@sbx3 rabbitmqctl stop_app
@sbx3 rabbitmqctl reset
@sbx3 rabbitmqctl join_cluster rabbit@sbx1
@sbx3 rabbitmqctl start_app
sleep 3
