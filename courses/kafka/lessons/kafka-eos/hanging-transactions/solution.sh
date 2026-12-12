# Find the transaction that holds back orders partition 0, and abort it.
TX="kafka-transactions.sh --bootstrap-server $KAFKA_BOOTSTRAP --command-config client.properties"

# One row per producer that wrote to the partition recently; an open transaction has a
# CurrentTransactionStartOffset (column 6), the others show None.
$TX describe-producers --topic "$TOPIC_ORDERS" --partition 0 | tee producers.txt
read PID START <<EOF2
$(awk 'NR > 1 && $6 ~ /^[0-9]+$/ { print $1, $6; exit }' producers.txt)
EOF2
echo "open transaction: producer $PID, started at offset $START"

$TX abort --topic "$TOPIC_ORDERS" --partition 0 --start-offset "$START"
echo "{\"producer_id\": $PID, \"start_offset\": $START}"
