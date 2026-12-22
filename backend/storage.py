import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pymysql

from .conversion.outline import Conversion

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "outputs"
DOWNLOAD_SECONDS = 7 * 24 * 60 * 60


def connect():
    try:
        return pymysql.connect(
            host=os.getenv("PRETTY3_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("PRETTY3_DB_PORT", "3306")),
            user=os.environ["PRETTY3_DB_USER"],
            password=os.environ["PRETTY3_DB_PASSWORD"],
            database=os.getenv("PRETTY3_DB_NAME", "pretty3_dev"),
            connect_timeout=3,
        )
    except (KeyError, ValueError, OverflowError) as exc:
        raise pymysql.OperationalError("Invalid MySQL configuration") from exc


def save_conversion(filename: str, result: Conversion, keep_ratio: bool, keyring: bool) -> int:
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = None
    conversion_id = None
    try:
        with connect() as connection:
            # Exclusive creation prevents identical uploads from sharing a file.
            with NamedTemporaryFile(dir=OUTPUT_DIR, suffix=".stl", delete=False) as output:
                path = Path(output.name)
                output.write(result.stl)
            relative_path = f"outputs/{path.name}"
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO conversions
                       (original_filename, width_mm, height_mm, thickness_mm,
                        keep_aspect_ratio, keyring_enabled, output_path, output_size_bytes)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        filename,
                        result.width_mm,
                        result.height_mm,
                        result.thickness_mm,
                        keep_ratio,
                        keyring,
                        relative_path,
                        path.stat().st_size,
                    ),
                )
                conversion_id = cursor.lastrowid
            connection.commit()
    except (OSError, pymysql.MySQLError):
        # A lost COMMIT reply can mean the insert already succeeded. Never remove
        # a file if the database confirms the row or the outcome is still unknown.
        if conversion_id is not None:
            with connect() as check, check.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM conversions WHERE output_path = %s", (relative_path,)
                )
                if cursor.fetchone() == (conversion_id,):
                    return conversion_id
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    return conversion_id


def read_conversion(conversion_id: int) -> bytes | None:
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT output_path, output_size_bytes FROM conversions
               WHERE id = %s AND UNIX_TIMESTAMP(created_at) > UNIX_TIMESTAMP() - %s""",
            (conversion_id, DOWNLOAD_SECONDS),
        )
        row = cursor.fetchone()
    if row is None:
        return None

    stored_path, expected_size = row
    relative = Path(stored_path)
    if (
        relative.is_absolute()
        or relative.parts[:1] != ("outputs",)
        or ".." in relative.parts
        or ":" in stored_path
        or "\x00" in stored_path
    ):
        return None
    root = OUTPUT_DIR.resolve()
    path = root.joinpath(*relative.parts[1:]).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".stl":
        return None
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    if len(data) != expected_size:
        raise OSError("Incomplete STL file")
    return data
