"""S3 for big files the server doesn't need on disk right now (the instance has ~300 GB).
A file keeps its path under data/; in S3 it lives at the same relative key. Off when S3_BUCKET is unset.
Editor projects that sit idle move to S3 whole and come back when they run again."""
import os
import shutil
from pathlib import Path

from .config import DATA

BUCKET = os.getenv("S3_BUCKET", "").strip()
REGION = os.getenv("S3_REGION", "us-east-1").strip()
_client = None


def enabled():
    return bool(BUCKET)


def _s3():
    global _client
    if _client is None:
        import boto3
        _client = boto3.client("s3", region_name=REGION)
    return _client


def key(path) -> str:
    return Path(path).resolve().relative_to(DATA).as_posix()


def url(path, expires=6 * 3600):
    """Signed link the browser can stream (seeking works); private bucket otherwise."""
    return _s3().generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key(path)}, ExpiresIn=expires)


def put_dir(d: Path, keep=lambda p: False):
    """Upload every file under d, then delete the local copies (except those `keep` says to keep)."""
    n = 0
    for f in sorted(p for p in Path(d).rglob("*") if p.is_file()):
        _s3().upload_file(str(f), BUCKET, key(f))
        n += f.stat().st_size
        if not keep(f):
            f.unlink()
    return n


def get_dir(d: Path):
    """Download everything under d's prefix that isn't on disk."""
    pre = key(d) + "/"
    for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=pre):
        for o in page.get("Contents", []):
            p = DATA / o["Key"]
            if not p.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
                _s3().download_file(BUCKET, o["Key"], str(p))


def delete(path):
    Path(path).unlink(missing_ok=True)
    if enabled():
        _s3().delete_object(Bucket=BUCKET, Key=key(path))


def delete_dir(d: Path):
    shutil.rmtree(d, ignore_errors=True)
    if not enabled():
        return
    pre = key(d) + "/"
    for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=pre):
        objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if objs:
            _s3().delete_objects(Bucket=BUCKET, Delete={"Objects": objs})


def disk_used() -> float:
    u = shutil.disk_usage(DATA)
    return u.used / u.total
