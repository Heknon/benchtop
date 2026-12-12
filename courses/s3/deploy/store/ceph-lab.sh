#!/bin/bash
# A single-node Ceph cluster for the S3 course: one monitor, one in-memory OSD
# (memstore) and the RADOS Gateway on :7480. Data lives in RAM and is gone on
# restart, which is what a lab wants. Not for production.
#
#   CEPH_DIR       working directory (default /var/lib/ceph-lab)
#   CEPH_PY        python that has the rados module, for the ceph CLI (default python3)
#   MEMSTORE_BYTES OSD capacity in RAM (default 2 GiB)
#   LC_DEBUG_INTERVAL  seconds that stand for one lifecycle "day" (default 10)
#   RGW_PORT       (default 7480)
#
# Prints READY when the gateway answers. Users are created by s3-lab-users.sh.
set -euo pipefail
D=${CEPH_DIR:-/var/lib/ceph-lab}
PY=${CEPH_PY:-python3}
PORT=${RGW_PORT:-7480}
rm -rf "$D"; mkdir -p "$D"/mon "$D"/osd "$D"/run "$D"/log
FSID=5e3c0a11-0b1e-4c7a-9d00-000000000053
cat > "$D/ceph.conf" <<CONF
[global]
fsid = $FSID
mon host = v2:127.0.0.1:3300
auth cluster required = none
auth service required = none
auth client required = none
ms client mode = crc
ms service mode = crc
ms cluster mode = crc
ms mon client mode = crc
ms mon service mode = crc
ms mon cluster mode = crc
ms bind ipv6 = false
run dir = $D/run
log file = $D/log/\$name.log
admin socket = $D/run/\$name.asok
osd pool default size = 1
osd pool default min size = 1
osd pool default pg num = 8
osd pool default pgp num = 8
mon allow pool size one = true
mon allow pool delete = true
mon max pg per osd = 1000
osd crush chooseleaf type = 0
mon data avail warn = 1
mon data avail crit = 0
[mon.a]
mon data = $D/mon
[osd.0]
osd data = $D/osd
osd objectstore = memstore
memstore device bytes = ${MEMSTORE_BYTES:-2147483648}
[client.rgw]
rgw frontends = beast port=$PORT
rgw lc debug interval = ${LC_DEBUG_INTERVAL:-10}
rgw crypt require ssl = false
rgw crypt s3 kms backend = testing
rgw crypt s3 kms encryption keys = lab-key=YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4eXoxMjM0NTY=
rgw enable usage log = true
rgw lc max worker = 1
CONF
export CEPH_CONF="$D/ceph.conf"
ceph() { "$PY" /usr/bin/ceph "$@"; }
monmaptool --create --clobber --fsid $FSID --addv a "[v2:127.0.0.1:3300]" "$D/monmap" >/dev/null
ceph-mon --mkfs -i a --monmap "$D/monmap"
ceph-mon -i a
# Clients (RGW) read defaults from the monitor's config database, not only this file.
for kv in "osd_pool_default_pg_num 8" "osd_pool_default_pgp_num 8" "mon_max_pg_per_osd 1000" \
          "osd_pool_default_size 1" "osd_pool_default_min_size 1" "mon_allow_pool_size_one true" \
          "osd_pool_default_pg_autoscale_mode off" "auth_client_required none" \
          "auth_service_required none" "auth_cluster_required none" "mon_warn_on_pool_no_redundancy false"; do
  ceph config set global $kv
done
ceph osd create >/dev/null
ceph-osd -i 0 --mkfs 2>/dev/null
ceph-osd -i 0
until ceph osd stat 2>/dev/null | grep -q "1 up"; do sleep 1; done
radosgw -n client.rgw
until curl -fs "localhost:$PORT" >/dev/null; do sleep 1; done
echo READY
