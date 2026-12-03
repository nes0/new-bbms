"""
The shadow site's nightly copy of the live legacy data (spec 08 §8.3, layer 3).

Each night the live server dumps its database (`mysqldump --xml`), compresses it and encrypts it to the shadow site's
certificate (tools/shadow/dump_legacy.sh), then uploads it to a private Spaces bucket. The shadow site's
`refresh_shadow` job downloads the newest dump, decrypts it with its private key and imports it into an emptied
database. Only the shadow site can read the dumps: the live server holds just the certificate (the public half).
"""

import gzip
from dataclasses import dataclass
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives.serialization import load_pem_private_key, pkcs7
from django.conf import settings


class ShadowError(Exception):
    pass


@dataclass
class Dump:
    key: str
    uploaded: datetime
    data: bytes  # still encrypted


def _bucket():
    import boto3  # only needed on the shadow site

    for name in ("SHADOW_DUMPS_BUCKET", "SHADOW_DUMPS_KEY", "SHADOW_DUMPS_SECRET"):
        if not getattr(settings, name):
            raise ShadowError(f"{name} isn't set")
    return boto3.client(
        "s3",
        endpoint_url=settings.SHADOW_DUMPS_ENDPOINT,
        region_name=settings.SHADOW_DUMPS_REGION,
        aws_access_key_id=settings.SHADOW_DUMPS_KEY,
        aws_secret_access_key=settings.SHADOW_DUMPS_SECRET,
    )


def newest_dump() -> Dump:
    """The most recently uploaded dump in the bucket."""
    s3 = _bucket()
    listing = s3.list_objects_v2(Bucket=settings.SHADOW_DUMPS_BUCKET, Prefix="dumps/")
    objects = [o for o in listing.get("Contents", []) if o["Key"].endswith(".p7m")]
    if not objects:
        raise ShadowError("No dumps in the bucket yet")
    newest = max(objects, key=lambda o: o["LastModified"])
    body = s3.get_object(Bucket=settings.SHADOW_DUMPS_BUCKET, Key=newest["Key"])["Body"].read()
    return Dump(key=newest["Key"], uploaded=newest["LastModified"], data=body)


def decrypt(data: bytes) -> bytes:
    """Decrypt a dump (PKCS#7 enveloped, DER, as `openssl smime -encrypt -binary -outform DER` makes) and unzip it."""
    if not (settings.SHADOW_DUMP_CERT and settings.SHADOW_DUMP_PRIVATE_KEY):
        raise ShadowError("SHADOW_DUMP_CERT and SHADOW_DUMP_PRIVATE_KEY must both be set")
    certificate = x509.load_pem_x509_certificate(settings.SHADOW_DUMP_CERT.encode())
    key = load_pem_private_key(settings.SHADOW_DUMP_PRIVATE_KEY.encode(), password=None)
    try:
        compressed = pkcs7.pkcs7_decrypt_der(data, certificate, key, [])
    except ValueError as error:
        raise ShadowError(f"Couldn't decrypt the dump ({error}): was it made for this site's certificate?") from error
    return gzip.decompress(compressed)
