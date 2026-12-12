# Find the transaction that holds back orders partition 0, and abort it.
TX="kafka-transactions.sh --bootstrap-server $KAFKA_BOOTSTRAP --command-config client.properties"

# Which transactional ids can this user see, and in what state?
$TX list

# TODO: find which producer has an open transaction on the partition, and from which offset;
# then abort it, and print {"producer_id": ..., "start_offset": ...}.
