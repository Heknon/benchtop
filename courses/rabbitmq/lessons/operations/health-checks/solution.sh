@sbx3 rabbitmq-diagnostics ping
@sbx3 rabbitmq-diagnostics check_running
@sbx2 rabbitmq-diagnostics check_local_alarms
@sbx2 rabbitmqctl set_vm_memory_high_watermark 0.4
@sbx1 lab connect sbx3
sleep 25
