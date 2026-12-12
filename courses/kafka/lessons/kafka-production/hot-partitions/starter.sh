# The dashboard group is minutes behind on `orders`, and adding consumers did not help.
# TODO 1: find the partition that holds most of the backlog and the key that fills it,
#         then print them as {"hot_partition": <n>, "hot_key": "<key>"}.
# TODO 2: write every order to `orders-v2` (TOPIC_ORDERS_V2) with a key that spreads the
#         load, keeping the JSON value as it is.
kafka-consumer-groups.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --list
echo '{"hot_partition": -1, "hot_key": "?"}'
