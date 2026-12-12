cd /home/user/rabbitmq-lab/deploy/cluster
date +%T; echo "disconnecting rmq3"
docker network disconnect cluster_default cluster-rmq3-1
for i in $(seq 1 12); do sleep 10; echo "$(date +%T) rmq3 running=$(docker compose exec -T rmq3 rabbitmqctl -q eval 'rabbit:is_running().' 2>&1|tail -1) rmq1 sees: $(docker compose exec -T rmq1 rabbitmqctl -q eval 'rabbit_nodes:list_running().' 2>&1|tail -1)"; done
echo "reconnecting"; docker network connect --alias rmq3 cluster_default cluster-rmq3-1
for i in $(seq 1 9); do sleep 10; echo "$(date +%T) rmq3 running=$(docker compose exec -T rmq3 rabbitmqctl -q eval 'rabbit:is_running().' 2>&1|tail -1) partitions: $(docker compose exec -T rmq1 rabbitmqctl -q eval 'rabbit_node_monitor:partitions().' 2>&1|tail -1)"; done
docker compose logs rmq3 2>&1 | grep -iE "partition|pause|minority" | tail -8
