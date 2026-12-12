#!/bin/sh
# Rebuild courses/kafka/target/ (not committed): the Kafka 4.3.2 binary install and
# source release, and the confluent-kafka 2.16.2 sdist, so docs/ and lesson citations
# resolve. Uses KAFKA_MIRROR (default archive.apache.org) and the pip index.
set -e
T="$(cd "$(dirname "$0")/.." && pwd)/target"
M=${KAFKA_MIRROR:-https://archive.apache.org/dist/kafka}
V=4.3.2
rm -rf "$T"; mkdir -p "$T"; cd "$T"
curl -fsSLO "$M/$V/kafka_2.13-$V.tgz"; curl -fsSLO "$M/$V/kafka_2.13-$V.tgz.sha512"
python3 - "$V" <<'PY'
import hashlib, sys
v = sys.argv[1]
want = "".join(open(f"kafka_2.13-{v}.tgz.sha512").read().split(":", 1)[1].split()).lower()
got = hashlib.sha512(open(f"kafka_2.13-{v}.tgz", "rb").read()).hexdigest()
sys.exit(0 if want == got else f"checksum mismatch for kafka_2.13-{v}.tgz")
PY
tar xzf "kafka_2.13-$V.tgz"
curl -fsSL "$M/$V/kafka-$V-src.tgz" | tar xz
pip download --no-deps --no-binary :all: confluent-kafka==2.16.2 -d sdist -q
tar xzf sdist/confluent_kafka-2.16.2.tar.gz
rm -rf sdist "kafka_2.13-$V.tgz" "kafka_2.13-$V.tgz.sha512"
echo "extracted into $T"
