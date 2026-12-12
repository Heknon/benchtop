rabbitmqctl set_permissions -p $VHOST $VHOST.app "" "^orders$" "^billing$"
