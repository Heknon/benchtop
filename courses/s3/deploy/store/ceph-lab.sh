#!/bin/bash
# A single-node Ceph cluster for the S3 course: one monitor, one in-memory OSD
# (memstore) and the RADOS Gateway on :7480. Data lives in RAM and is gone on
# restart, which is what a lab wants. Not for production.
#
#   CEPH_DIR       working directory (default /var/lib/ceph-lab)
#   CEPH_PY        python that has the rados module, for the ceph CLI (default python3)
#   MEMSTORE_BYTES OSD capacity in RAM (default 2 GiB)
#   LC_DEBUG_INTERVAL  seconds that stand for one lifecycle "day" (default 10)
#   GC_MIN_WAIT    seconds before RGW frees deleted data (default 60)
#   RGW_PORT       (default 7480)
#   RGW_ADMIN_KEY / RGW_ADMIN_SECRET  keys of the lab's admin user (Admin Ops API)
#   CEPH_FOREGROUND=1  stay in the foreground until the gateway exits (containers)
#
# Prints READY when the gateway answers. Learner users are created by the
# Benchtop S3 engine through the Admin Ops API, with the admin user made here.
set -euo pipefail
D=${CEPH_DIR:-/var/lib/ceph-lab}
PY=${CEPH_PY:-python3}
PORT=${RGW_PORT:-7480}
mkdir -p "$D"; rm -rf "${D:?}"/*; mkdir -p "$D"/mon "$D"/osd "$D"/run "$D"/log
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
# Free deleted and overwritten data after a minute, not the default two hours:
# in RAM, two hours of lessons and docshare traffic fill the OSD.
rgw gc obj min wait = ${GC_MIN_WAIT:-60}
rgw gc processor period = 60
rgw gc processor max time = 60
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
# The first start creates the default realm-less zonegroup and zone. Then add a
# second storage class for the transition lessons and the lab's admin user, and
# restart the gateway so it serves the new placement.
radosgw -n client.rgw
until curl -fs "localhost:$PORT" >/dev/null; do sleep 1; done
radosgw-admin zonegroup placement add --rgw-zonegroup default --placement-id default-placement --storage-class COLD >/dev/null
radosgw-admin zone placement add --rgw-zone default --placement-id default-placement --storage-class COLD --data-pool default.rgw.cold.data >/dev/null
radosgw-admin user create --uid labadmin --display-name "Benchtop lab admin" \
  --access-key "${RGW_ADMIN_KEY:-LABADMIN}" --secret "${RGW_ADMIN_SECRET:-LABADMINSECRET}" \
  --caps "users=*;buckets=*;usage=read;metadata=*;info=read;accounts=*;roles=*;user-policy=*;ratelimit=*" >/dev/null
# Caps cover users and buckets; reading and deleting accounts over the Admin Ops API also needs the admin flag.
radosgw-admin user modify --uid labadmin --admin >/dev/null
pkill -x radosgw || kill "$(cat "$D/run/client.rgw.pid" 2>/dev/null)" 2>/dev/null || true
while curl -fs "localhost:$PORT" >/dev/null 2>&1; do sleep 0.5; done
radosgw -n client.rgw
until curl -fs "localhost:$PORT" >/dev/null; do sleep 1; done
echo READY
if [ "${CEPH_FOREGROUND:-0}" = 1 ]; then
  while pgrep -x radosgw >/dev/null; do sleep 5; done
  echo "radosgw exited" >&2
  exit 1
fi
