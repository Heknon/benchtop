#!/bin/sh
# Copy the artifacts the S3 course cites into courses/s3/target/ (not committed):
# botocore's S3, IAM and SNS API models, boto3's transfer manager, botocore's retry
# handlers, and Ceph RGW's option list. Run where boto3 and radosgw are installed
# (the Benchtop image, or the s3 store image).
set -e
T="$(dirname "$0")/../target"
rm -rf "$T"; mkdir -p "$T/botocore" "$T/boto3" "$T/ceph"
BC=$(python3 -c "import botocore,os;print(os.path.dirname(botocore.__file__))")
B3=$(python3 -c "import boto3,os;print(os.path.dirname(boto3.__file__))")
for svc in s3 iam sns sts; do
  d=$(ls -d "$BC/data/$svc"/*/ | tail -1)
  mkdir -p "$T/botocore/data/$svc"
  if [ -f "$d/service-2.json.gz" ]; then gunzip -c "$d/service-2.json.gz" > "$T/botocore/data/$svc/service-2.json"; else cp "$d/service-2.json" "$T/botocore/data/$svc/"; fi
done
cp "$BC/data/_retry.json" "$T/botocore/data/" 2>/dev/null || true
mkdir -p "$T/botocore/retries" "$T/boto3/s3"
cp "$BC/retries/standard.py" "$BC/retries/adaptive.py" "$BC/retries/throttling.py" "$T/botocore/retries/"
cp "$BC/config.py" "$BC/signers.py" "$T/botocore/"
cp "$B3/s3/transfer.py" "$B3/s3/inject.py" "$T/boto3/s3/"
if command -v radosgw >/dev/null; then
  radosgw --show-config --no-mon-config 2>/dev/null > "$T/ceph/rgw-options.txt" || true
  radosgw --version > "$T/ceph/VERSION"
fi
python3 -c "import boto3;print('boto3', boto3.__version__)" > "$T/VERSION"
echo "extracted into $T"
