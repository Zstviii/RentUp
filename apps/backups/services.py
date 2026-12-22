import hashlib
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError


def backup_directory():
    base = getattr(settings, "RENTUP_BACKUP_DIR", None)
    directory = Path(base) if base else Path(settings.BASE_DIR) / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    return directory.resolve()


def _database_env():
    database = settings.DATABASES["default"]
    env = os.environ.copy()
    password = database.get("PASSWORD") or ""
    if password:
        env["PGPASSWORD"] = str(password)
    return env


def _database_arguments():
    database = settings.DATABASES["default"]
    if database["ENGINE"] != "django.db.backends.postgresql":
        raise ValidationError("Резервное копирование поддерживается только для PostgreSQL.")
    return [
        "--host", str(database.get("HOST") or "127.0.0.1"),
        "--port", str(database.get("PORT") or "5432"),
        "--username", str(database.get("USER") or ""),
        "--dbname", str(database["NAME"]),
    ]


def _safe_filename(filename):
    path = Path(filename)
    if path.name != filename or filename in ("", ".", ".."):
        raise ValidationError("Некорректное имя резервной копии.")
    if not filename.endswith(".dump"):
        raise ValidationError("Ожидается файл резервной копии формата PostgreSQL.")
    return filename


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(*, label="manual"):
    directory = backup_directory()
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"rentup-{label}-{timestamp}-{os.getpid()}.dump"
    path = directory / filename
    command = ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", *_database_arguments()]

    try:
        with path.open("wb") as output:
            process = subprocess.run(
                command,
                stdout=output,
                stderr=subprocess.PIPE,
                env=_database_env(),
                check=False,
            )
        if process.returncode != 0:
            path.unlink(missing_ok=True)
            raise ValidationError("Не удалось создать резервную копию PostgreSQL.")
        if path.stat().st_size == 0:
            path.unlink(missing_ok=True)
            raise ValidationError("Созданная резервная копия пустая.")
        checksum = sha256_file(path)
        manifest = {
            "filename": filename,
            "sha256": checksum,
            "created_at": datetime.now().isoformat(),
            "size": path.stat().st_size,
        }
        path.with_suffix(".json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path, manifest
    except (OSError, subprocess.SubprocessError) as error:
        path.unlink(missing_ok=True)
        raise ValidationError("Ошибка создания резервной копии.") from error


def validate_backup(filename):
    filename = _safe_filename(filename)
    path = (backup_directory() / filename).resolve()
    if not path.is_file() or backup_directory() not in path.parents:
        raise ValidationError("Резервная копия не найдена.")

    manifest_path = path.with_suffix(".json")
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("sha256") != sha256_file(path):
                raise ValidationError("Контрольная сумма резервной копии не совпадает.")
        except json.JSONDecodeError as error:
            raise ValidationError("Манифест резервной копии повреждён.") from error

    try:
        process = subprocess.run(
            ["pg_restore", "--list", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_database_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValidationError("Не удалось проверить резервную копию.") from error

    if process.returncode != 0 or not process.stdout:
        raise ValidationError("Файл повреждён или не является резервной копией PostgreSQL.")
    return path


def list_backups():
    directory = backup_directory()
    items = []
    for path in sorted(directory.glob("*.dump"), key=lambda item: item.stat().st_mtime, reverse=True):
        manifest_path = path.with_suffix(".json")
        valid = True
        reason = ""
        try:
            validate_backup(path.name)
        except ValidationError as error:
            valid = False
            reason = "; ".join(error.messages)
        items.append({
            "filename": path.name,
            "created_at": datetime.fromtimestamp(path.stat().st_mtime),
            "size": path.stat().st_size,
            "valid": valid,
            "reason": reason,
            "manifest": manifest_path.is_file(),
        })
    return items


def restore_backup(filename):
    path = validate_backup(filename)
    pre_restore, _ = create_backup(label="pre-restore")
    command = [
        "pg_restore",
        "--dbname", str(settings.DATABASES["default"]["NAME"]),
        "--host", str(settings.DATABASES["default"].get("HOST") or "127.0.0.1"),
        "--port", str(settings.DATABASES["default"].get("PORT") or "5432"),
        "--username", str(settings.DATABASES["default"].get("USER") or ""),
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "--exit-on-error",
        "--single-transaction",
        str(path),
    ]
    try:
        process = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_database_env(),
            check=False,
        )
        if process.returncode != 0:
            raise ValidationError(
                "Восстановление отклонено или прервано. Резервная копия до восстановления сохранена отдельно."
            )
        return pre_restore
    except (OSError, subprocess.SubprocessError) as error:
        raise ValidationError("Ошибка выполнения восстановления.") from error
