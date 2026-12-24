import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone


_MANIFEST_FIELDS = {"version", "filename", "sha256", "created_at", "size"}
_CONNECTION_OPTION_ENV = {
    "application_name": "PGAPPNAME",
    "channel_binding": "PGCHANNELBINDING",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "gssencmode": "PGGSSENCMODE",
    "options": "PGOPTIONS",
    "passfile": "PGPASSFILE",
    "service": "PGSERVICE",
    "servicefile": "PGSERVICEFILE",
    "sslcert": "PGSSLCERT",
    "sslcrl": "PGSSLCRL",
    "sslcrldir": "PGSSLCRLDIR",
    "sslkey": "PGSSLKEY",
    "sslmode": "PGSSLMODE",
    "sslpassword": "PGSSLPASSWORD",
    "sslrootcert": "PGSSLROOTCERT",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
}


def backup_directory():
    base = getattr(settings, "RENTUP_BACKUP_DIR", None)
    directory = (
        Path(base).expanduser()
        if base
        else Path.home() / ".local" / "share" / "rentup" / "backups"
    ).resolve()

    public_directories = [Path(settings.BASE_DIR).resolve()]
    static_root = getattr(settings, "STATIC_ROOT", None)
    if static_root:
        public_directories.append(Path(static_root).resolve())
    if any(directory == public or public in directory.parents for public in public_directories):
        raise ValidationError(
            "Каталог резервных копий должен находиться вне каталога проекта и статики."
        )

    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
    except OSError as error:
        raise ValidationError("Не удалось подготовить защищённый каталог резервных копий.") from error
    return directory


def _database_env():
    database = settings.DATABASES["default"]
    env = os.environ.copy()
    password = database.get("PASSWORD") or ""
    if password:
        env["PGPASSWORD"] = str(password)

    for option, variable in _CONNECTION_OPTION_ENV.items():
        value = (database.get("OPTIONS") or {}).get(option)
        if value is not None:
            env[variable] = str(value)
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
    if (
        not isinstance(filename, str)
        or Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
        or filename in ("", ".", "..")
    ):
        raise ValidationError("Некорректное имя резервной копии.")
    if not filename.endswith(".dump"):
        raise ValidationError("Ожидается файл резервной копии формата PostgreSQL.")
    return filename


def _safe_label(label):
    label = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(label)).strip("-_")
    return (label or "manual")[:32]


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _temporary_file(directory, *, prefix, suffix, content=None):
    descriptor, name = tempfile.mkstemp(
        prefix=prefix,
        suffix=suffix,
        dir=directory,
    )
    path = Path(name)
    try:
        os.fchmod(descriptor, 0o600)
        if content is not None:
            stream = os.fdopen(descriptor, "wb")
            descriptor = None
            with stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        else:
            os.close(descriptor)
            descriptor = None
    except OSError:
        if descriptor is not None:
            os.close(descriptor)
        path.unlink(missing_ok=True)
        raise
    return path


def _check_archive(path):
    try:
        process = subprocess.run(
            ["pg_restore", "--list", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_database_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValidationError("Не удалось проверить структуру резервной копии.") from error
    if process.returncode != 0 or not process.stdout:
        raise ValidationError("Архив повреждён или не содержит структуры PostgreSQL.")


def _sync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def create_backup(*, label="manual"):
    directory = backup_directory()
    timestamp = timezone.now()
    filename = (
        f"rentup-{_safe_label(label)}-{timestamp.strftime('%Y%m%d-%H%M%S')}-"
        f"{uuid.uuid4().hex}.dump"
    )
    path = directory / filename
    manifest_path = path.with_suffix(".json")
    temporary_dump = None
    temporary_manifest = None
    published_dump = False
    published_manifest = False

    try:
        temporary_dump = _temporary_file(
            directory,
            prefix=".rentup-dump-",
            suffix=".tmp",
        )
        command = [
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "--no-privileges",
            *_database_arguments(),
        ]
        with temporary_dump.open("wb") as output:
            process = subprocess.run(
                command,
                stdout=output,
                stderr=subprocess.PIPE,
                env=_database_env(),
                check=False,
            )
            output.flush()
            os.fsync(output.fileno())
        if process.returncode != 0:
            raise ValidationError("Не удалось создать резервную копию PostgreSQL.")
        if temporary_dump.stat().st_size == 0:
            raise ValidationError("Созданная резервная копия пуста.")
        _check_archive(temporary_dump)

        manifest = {
            "version": 1,
            "filename": filename,
            "sha256": sha256_file(temporary_dump),
            "created_at": timestamp.isoformat(),
            "size": temporary_dump.stat().st_size,
        }
        manifest_bytes = json.dumps(
            manifest,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        ).encode("utf-8")
        temporary_manifest = _temporary_file(
            directory,
            prefix=".rentup-manifest-",
            suffix=".tmp",
            content=manifest_bytes,
        )

        os.link(temporary_dump, path)
        published_dump = True
        os.link(temporary_manifest, manifest_path)
        published_manifest = True
        _sync_directory(directory)
        return path, manifest
    except ValidationError:
        if published_manifest:
            manifest_path.unlink(missing_ok=True)
        if published_dump:
            path.unlink(missing_ok=True)
        raise
    except (OSError, subprocess.SubprocessError) as error:
        if published_manifest:
            manifest_path.unlink(missing_ok=True)
        if published_dump:
            path.unlink(missing_ok=True)
        raise ValidationError("Ошибка создания резервной копии.") from error
    finally:
        if temporary_dump is not None:
            temporary_dump.unlink(missing_ok=True)
        if temporary_manifest is not None:
            temporary_manifest.unlink(missing_ok=True)


def _read_manifest(path, *, filename):
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValidationError("Манифест резервной копии повреждён или недоступен.") from error

    if not isinstance(manifest, dict) or set(manifest) != _MANIFEST_FIELDS:
        raise ValidationError("Содержимое манифеста резервной копии некорректно.")
    if (
        manifest["version"] != 1
        or manifest["filename"] != filename
        or type(manifest["size"]) is not int
        or not isinstance(manifest["sha256"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", manifest["sha256"])
        or not isinstance(manifest["created_at"], str)
    ):
        raise ValidationError("Манифест не соответствует файлу резервной копии.")
    try:
        datetime.fromisoformat(manifest["created_at"])
    except ValueError as error:
        raise ValidationError("Дата в манифесте резервной копии некорректна.") from error
    return manifest


def validate_backup(filename):
    filename = _safe_filename(filename)
    directory = backup_directory()
    path = directory / filename
    manifest_path = path.with_suffix(".json")
    if path.is_symlink() or not path.is_file():
        raise ValidationError("Резервная копия не найдена.")
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValidationError("Манифест резервной копии отсутствует.")

    manifest = _read_manifest(manifest_path, filename=filename)
    if manifest["size"] != path.stat().st_size:
        raise ValidationError("Размер резервной копии не совпадает с манифестом.")
    if manifest["sha256"] != sha256_file(path):
        raise ValidationError("Контрольная сумма резервной копии не совпадает.")

    _check_archive(path)
    return path


def list_backups():
    directory = backup_directory()
    items = []
    for path in sorted(
        directory.glob("*.dump"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ):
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


def restore_backup(filename, *, confirmed=False):
    if confirmed is not True:
        raise ValidationError("Для восстановления требуется явное подтверждение.")

    path = validate_backup(filename)
    pre_restore, _ = create_backup(label="pre-restore")
    command = [
        "pg_restore",
        *_database_arguments(),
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
                "Восстановление не выполнено. До начала операции создана отдельная "
                "резервная копия текущего состояния."
            )
        return pre_restore
    except (OSError, subprocess.SubprocessError) as error:
        raise ValidationError(
            "Ошибка выполнения восстановления. Предварительная резервная копия сохранена."
        ) from error
