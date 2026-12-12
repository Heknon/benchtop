@sbx1 rabbitmqctl cluster_status
@sbx2 rabbitmqctl stop_app
@sbx2 rabbitmqctl reset
@sbx2 rabbitmqctl join_cluster rabbit@sbx1
@sbx2 rabbitmqctl start_app
@sbx3 rabbitmqctl stop_app
@sbx3 rabbitmqctl reset
@sbx3 rabbitmqctl join_cluster rabbit@sbx1
@sbx3 rabbitmqctl start_app
sleep 3
