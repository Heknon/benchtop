@sbx1 rabbitmqctl cluster_status
@sbx1 rabbitmqctl list_feature_flags name state stability
@sbx3 rabbitmq-diagnostics check_if_node_is_mirror_sync_critical
@sbx3 rabbitmq-upgrade drain
@sbx1 lab upgrade sbx3 rabbitmq:3.13-management
sleep 30
@sbx1 rabbitmqctl enable_feature_flag all
sleep 3
