# Environment for running the Benchtop API and the order platform against scripts/lab.sh,
# without containers:  . courses/kafka/scripts/lab-env.sh
_C=$(cd "$(dirname "${BASH_SOURCE:-$0}")/.." && pwd)
LAB=${KAFKA_LAB:-/tmp/kafka-course-lab}
export KAFKA_HOME=$_C/target/kafka_2.13-4.3.2
export BENCHTOP_COURSES=kafka BENCHTOP_AUTH=open BENCHTOP_RELOAD=true
export BENCHTOP_KAFKA_BOOTSTRAP=localhost:19091,localhost:19092,localhost:19093
export BENCHTOP_KAFKA_RUNNER_BOOTSTRAP=$BENCHTOP_KAFKA_BOOTSTRAP
export BENCHTOP_KAFKA_RUNNER_SSL_BOOTSTRAP=localhost:19291,localhost:19292,localhost:19293
export BENCHTOP_KAFKA_REGISTRY_URL=http://localhost:18081/apis/ccompat/v7
export BENCHTOP_KAFKA_RUNNER_REGISTRY_URL=$BENCHTOP_KAFKA_REGISTRY_URL
export BENCHTOP_KAFKA_CONNECT_URL=http://localhost:18083
export BENCHTOP_KAFKA_CONNECT_FILES=$LAB/connect-files
export BENCHTOP_KAFKA_RUNNER_API=http://127.0.0.1:8000
export BENCHTOP_KAFKA_CA_FILE=$_C/deploy/kafka/tls/ca.pem
export BENCHTOP_KAFKA_CONTROLLER_DRIVER=local
export VICTORIAMETRICS_URL=http://localhost:18428 VICTORIAMETRICS_PUBLIC_URL=http://localhost:18428
export KAFKA_ORDERS_URL=http://localhost:8090
# The order platform (scenarios/orders/app.py) as the admin:
export KAFKA_BOOTSTRAP=$BENCHTOP_KAFKA_BOOTSTRAP KAFKA_USERNAME=admin KAFKA_PASSWORD=admin-secret
export ORDERS_REGISTRY_URL=$BENCHTOP_KAFKA_REGISTRY_URL ORDERS_CONNECT_URL=$BENCHTOP_KAFKA_CONNECT_URL
export ORDERS_WAREHOUSE_FILE=$LAB/connect-files/warehouse/shipments.txt
