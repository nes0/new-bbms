#!/usr/bin/env python3
"""
Upload one file to a private DigitalOcean Spaces (S3) bucket. Runs on the live legacy server, whose Python is 3.5,
so it uses only the standard library and no syntax newer than 3.5 (no f-strings).

    python3 upload_to_spaces.py /etc/bbms-shadow/upload.env FILE KEY

upload.env (root-only) holds SPACES_KEY, SPACES_SECRET, SPACES_BUCKET and SPACES_REGION (e.g. lon1). The file is
uploaded as KEY (e.g. dumps/bbms-20261203T063000Z.xml.gz.p7m), private, with an AWS Signature Version 4 request.
"""

import datetime
import hashlib
import hmac
import sys
import urllib.error
import urllib.request


def read_env(path):
    values = {}
    with open(path) as lines:
        for line in lines:
            line = line.strip()
            if line and not line.startswith("#"):
                name, _, value = line.partition("=")
                values[name.strip()] = value.strip()
    return values


def sign(key, message):
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def upload(env, path, key):
    region, bucket = env["SPACES_REGION"], env["SPACES_BUCKET"]
    host = "{0}.{1}.digitaloceanspaces.com".format(bucket, region)
    with open(path, "rb") as source:
        body = source.read()
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    headers = {
        "host": host,
        "x-amz-acl": "private",
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    names = sorted(headers)
    canonical = "\n".join(
        ["PUT", "/" + key, "", "".join("{0}:{1}\n".format(n, headers[n]) for n in names), ";".join(names), payload_hash]
    )
    scope = "{0}/{1}/s3/aws4_request".format(day, region)
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    signing_key = sign(sign(sign(sign(("AWS4" + env["SPACES_SECRET"]).encode(), day), region), "s3"), "aws4_request")
    signature = hmac.new(signing_key, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["Authorization"] = "AWS4-HMAC-SHA256 Credential={0}/{1}, SignedHeaders={2}, Signature={3}".format(
        env["SPACES_KEY"], scope, ";".join(names), signature
    )
    request = urllib.request.Request("https://{0}/{1}".format(host, key), data=body, method="PUT", headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.status


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    try:
        status = upload(read_env(sys.argv[1]), sys.argv[2], sys.argv[3])
    except urllib.error.HTTPError as error:
        sys.exit("Upload refused: HTTP {0} {1}".format(error.code, error.reason))
    print("Uploaded {0} ({1})".format(sys.argv[3], status))
