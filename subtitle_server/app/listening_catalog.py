"""公共听力资料：目录记在数据库，文件正文放在 listening/ 磁盘目录。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import ListeningCollection, ListeningFileRow, ListeningTestRow
from app.names import validate_listening_name, validate_listening_path
from app.storage import StorageError, absolute_path, atomic_write, read_bytes, sha256_hex
from app.timeutil import iso_z_seconds, utc_now_naive

LISTENING_FILE_LIMIT = 12 * 1024 * 1024


class ListeningRejected(Exception):
    pass


def library_document(db: Session) -> dict:
    collections = list(db.scalars(select(ListeningCollection).order_by(ListeningCollection.name)))
    tests = list(db.scalars(select(ListeningTestRow).order_by(ListeningTestRow.name)))
    files = list(db.scalars(select(ListeningFileRow).order_by(ListeningFileRow.relative_path)))
    tests_by_collection: dict[int, list[ListeningTestRow]] = {}
    files_by_test: dict[int, list[ListeningFileRow]] = {}
    for test in tests:
        tests_by_collection.setdefault(test.collection_id, []).append(test)
    for item in files:
        files_by_test.setdefault(item.test_id, []).append(item)
    return {
        "collections": [
            {
                "id": collection.id,
                "name": collection.name,
                "updated_at": iso_z_seconds(collection.updated_at),
                "tests": [
                    _test_document(test, files_by_test.get(test.id, []))
                    for test in tests_by_collection.get(collection.id, [])
                ],
            }
            for collection in collections
        ]
    }


def test_document(db: Session, test_id: int) -> dict:
    test = db.get(ListeningTestRow, test_id)
    if test is None:
        raise ListeningRejected("没有这套试题")
    collection = db.get(ListeningCollection, test.collection_id)
    files = list(
        db.scalars(
            select(ListeningFileRow)
            .where(ListeningFileRow.test_id == test.id)
            .order_by(ListeningFileRow.relative_path)
        )
    )
    payload = _test_document(test, files)
    payload["collection_id"] = test.collection_id
    payload["collection"] = collection.name if collection is not None else ""
    return payload


def read_test_file(db: Session, settings: Settings, test_id: int, relative_path: str) -> tuple[bytes, str]:
    path = validate_listening_path(relative_path)
    row = db.scalar(
        select(ListeningFileRow).where(
            ListeningFileRow.test_id == test_id,
            ListeningFileRow.relative_path == path,
        )
    )
    if row is None:
        raise ListeningRejected("没有这份文件")
    try:
        data = read_bytes(absolute_path(settings.data_dir, row.disk_path))
    except StorageError as exc:
        raise ListeningRejected("云端文件无法读取") from exc
    return data, Path(path).name


def upsert_collection(db: Session, name: str) -> ListeningCollection:
    cleaned = validate_listening_name(name, "资料集名称")
    row = db.scalar(select(ListeningCollection).where(ListeningCollection.name == cleaned))
    now = utc_now_naive()
    if row is None:
        row = ListeningCollection(name=cleaned, updated_at=now)
        db.add(row)
        db.flush()
    else:
        row.updated_at = now
    db.commit()
    db.refresh(row)
    return row


def upsert_test(db: Session, collection_name: str, test_name: str) -> ListeningTestRow:
    collection = upsert_collection(db, collection_name)
    cleaned = validate_listening_name(test_name, "试题名称")
    row = db.scalar(
        select(ListeningTestRow).where(
            ListeningTestRow.collection_id == collection.id,
            ListeningTestRow.name == cleaned,
        )
    )
    now = utc_now_naive()
    if row is None:
        row = ListeningTestRow(collection_id=collection.id, name=cleaned, updated_at=now)
        db.add(row)
        db.flush()
    else:
        row.updated_at = now
    collection.updated_at = now
    db.commit()
    db.refresh(row)
    return row


def save_test_file(
    db: Session,
    settings: Settings,
    test_id: int,
    relative_path: str,
    data: bytes,
) -> ListeningFileRow:
    test = db.get(ListeningTestRow, test_id)
    if test is None:
        raise ListeningRejected("没有这套试题")
    path = validate_listening_path(relative_path)
    if len(data) > LISTENING_FILE_LIMIT:
        raise ListeningRejected("单份听力文件不能超过 12MB")
    digest = sha256_hex(data)
    disk_path = f"listening/{test.collection_id}/{test.id}/{path}"
    try:
        atomic_write(absolute_path(settings.data_dir, disk_path), data)
    except StorageError as exc:
        raise ListeningRejected("云端文件写入失败") from exc
    now = utc_now_naive()
    row = db.scalar(
        select(ListeningFileRow).where(
            ListeningFileRow.test_id == test.id,
            ListeningFileRow.relative_path == path,
        )
    )
    if row is None:
        row = ListeningFileRow(
            test_id=test.id,
            relative_path=path,
            content_hash=digest,
            size_bytes=len(data),
            disk_path=disk_path,
            updated_at=now,
        )
        db.add(row)
    else:
        row.content_hash = digest
        row.size_bytes = len(data)
        row.disk_path = disk_path
        row.updated_at = now
    test.updated_at = now
    collection = db.get(ListeningCollection, test.collection_id)
    if collection is not None:
        collection.updated_at = now
    db.commit()
    db.refresh(row)
    return row


def keep_test_files(db: Session, settings: Settings, test_id: int, paths: list[str]) -> dict:
    test = db.get(ListeningTestRow, test_id)
    if test is None:
        raise ListeningRejected("没有这套试题")
    keep = {validate_listening_path(path) for path in paths}
    rows = list(db.scalars(select(ListeningFileRow).where(ListeningFileRow.test_id == test.id)))
    for row in rows:
        if row.relative_path in keep:
            continue
        try:
            absolute_path(settings.data_dir, row.disk_path).unlink(missing_ok=True)
        except (OSError, StorageError):
            pass
        db.delete(row)
    now = utc_now_naive()
    test.updated_at = now
    collection = db.get(ListeningCollection, test.collection_id)
    if collection is not None:
        collection.updated_at = now
    db.commit()
    return test_document(db, test.id)


def _test_document(test: ListeningTestRow, files: list[ListeningFileRow]) -> dict:
    return {
        "id": test.id,
        "name": test.name,
        "updated_at": iso_z_seconds(test.updated_at),
        "files": [
            {
                "path": item.relative_path,
                "size": item.size_bytes,
                "content_hash": item.content_hash,
            }
            for item in files
        ],
    }
