import io

from minio import Minio

from app.core.config import settings


def get_minio_client() -> Minio:
    """Instantiate a MinIO client bounded to application settings."""
    return Minio(
        endpoint=settings.MINIO_ENDPOINT,
        access_key=settings.MINIO_ROOT_USER,
        secret_key=settings.MINIO_ROOT_PASSWORD,
        secure=settings.MINIO_USE_SSL,
    )


def ensure_coa_bucket_exists() -> None:
    """Guarantees that the immutable regulatory certificates bucket exists."""
    client = get_minio_client()
    bucket = settings.MINIO_BUCKET_COA
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)


def upload_certificate_pdf(object_name: str, pdf_bytes: bytes) -> str:
    """
    Persists immutable regulatory release PDF to MinIO WORM storage.
    Returns object key path.
    """
    ensure_coa_bucket_exists()
    client = get_minio_client()
    data_stream = io.BytesIO(pdf_bytes)
    client.put_object(
        bucket_name=settings.MINIO_BUCKET_COA,
        object_name=object_name,
        data=data_stream,
        length=len(pdf_bytes),
        content_type="application/pdf",
    )
    return object_name


def get_certificate_pdf_stream(object_name: str) -> io.BytesIO:
    """Retrieves PDF bytes stream from MinIO."""
    client = get_minio_client()
    response = client.get_object(
        bucket_name=settings.MINIO_BUCKET_COA,
        object_name=object_name,
    )
    try:
        return io.BytesIO(response.read())
    finally:
        response.close()
        response.release_conn()


def put_object(bucket: str, object_name: str, data: bytes, content_type: str) -> str:
    """Generic upload used by report exports (creates the bucket on first use)."""
    client = get_minio_client()
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    client.put_object(
        bucket_name=bucket,
        object_name=object_name,
        data=io.BytesIO(data),
        length=len(data),
        content_type=content_type,
    )
    return object_name


def get_object_bytes(bucket: str, object_name: str) -> bytes:
    client = get_minio_client()
    response = client.get_object(bucket_name=bucket, object_name=object_name)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def put_worm_object(
    bucket: str, object_name: str, data: bytes, content_type: str, retain_until
) -> bool:  # noqa: ANN001
    """
    Stores an object under S3 Object Lock in COMPLIANCE mode (WORM): until ``retain_until`` nobody,
    including administrators and the root account, can overwrite or delete it.
    Returns False (and stores normally) if the bucket was created without Object Lock, e.g. a
    legacy bucket - callers record that the copy is not WORM-protected.
    """
    import structlog
    from minio.commonconfig import COMPLIANCE
    from minio.error import S3Error
    from minio.retention import Retention

    from app.core.config import settings

    client = get_minio_client()
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket, object_lock=settings.COA_OBJECT_LOCK)
    kwargs = {}
    if settings.COA_OBJECT_LOCK:
        kwargs = {"retention": Retention(COMPLIANCE, retain_until), "legal_hold": False}
    try:
        client.put_object(
            bucket, object_name, io.BytesIO(data), len(data), content_type=content_type, **kwargs
        )
        return bool(kwargs)
    except S3Error as exc:
        if not kwargs or exc.code not in (
            "InvalidRequest",
            "ObjectLockConfigurationNotFoundError",
            "InvalidBucketState",
        ):
            raise
        structlog.get_logger("storage").warning(
            "storage.worm_unavailable", bucket=bucket, error=exc.code
        )
        client.put_object(
            bucket, object_name, io.BytesIO(data), len(data), content_type=content_type
        )
        return False
