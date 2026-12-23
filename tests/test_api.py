"""API and storage tests (week 5, cases 33-42 and 53-54).

Requests run in-process through the ASGI interface. MySQL and the outputs folder are
replaced with mocks and a temporary directory, so real data is never touched.
"""

import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import cv2
import pymysql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import conversions, storage  # noqa: E402
from backend.main import app  # noqa: E402
from tests.test_image_processing import encode, frame, page  # noqa: E402

BOUNDARY = "pretty3-test-boundary"


def request(method, path, fields=None, file=None):
    body = b""
    headers = [(b"host", b"testserver")]
    if fields is not None or file is not None:
        parts = []
        for name, value in (fields or {}).items():
            parts.append(
                f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            )
        if file is not None:
            filename, data, kind = file
            parts.append(
                f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                f"Content-Type: {kind}\r\n\r\n".encode() + data + b"\r\n"
            )
        body = b"".join(parts) + f"--{BOUNDARY}--\r\n".encode()
        headers += [
            (b"content-type", f"multipart/form-data; boundary={BOUNDARY}".encode()),
            (b"content-length", str(len(body)).encode()),
        ]
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": headers, "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    pending = [{"type": "http.request", "body": body, "more_body": False}]
    sent = []

    async def receive():
        return pending.pop(0) if pending else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(message for message in sent if message["type"] == "http.response.start")
    content = b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, content


def post(fields=None, data=None, filename="drawing.png", kind="image/png"):
    form = {"width_mm": "50"}
    form.update(fields or {})
    form = {key: value for key, value in form.items() if value is not None}
    status, headers, content = request(
        "POST", "/api/conversions", form, (filename, encode(frame(pad=20)) if data is None else data, kind)
    )
    return status, json.loads(content)


def broken_ring():
    pixels = page(400, 400)
    cv2.circle(pixels, (200, 200), 180, 0, 8)
    pixels[197:203, 200:] = 255
    return encode(pixels)


class FakeConnection:
    """Minimal PyMySQL stand-in that records SQL and returns a prepared row."""

    def __init__(self, row=None, fail_on_execute=False):
        self.row = row
        self.fail_on_execute = fail_on_execute
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params):
        self.executed.append((sql, params))
        if self.fail_on_execute:
            raise pymysql.OperationalError(2013, "Lost connection")

    def fetchone(self):
        return self.row

    def commit(self):
        pass


class Api(unittest.TestCase):
    def setUp(self):
        saver = mock.patch.object(conversions.storage, "save_conversion", return_value=42)
        self.save = saver.start()
        self.addCleanup(saver.stop)

    def test_33_created(self):
        status, body = post()
        self.assertEqual(status, 201)
        self.assertEqual(body["id"], 42)
        self.assertEqual(body["filename"], "pretty3-42.stl")
        self.assertEqual(body["download_url"], "/api/conversions/42/download")
        self.assertEqual((body["width_mm"], body["height_mm"], body["thickness_mm"]), (50, 40, 3))
        self.assertGreater(body["size_bytes"], 0)
        self.assertEqual(body["warnings"], [])
        filename, result, keep_ratio, keyring = self.save.call_args.args
        self.assertEqual((filename, keep_ratio, keyring), ("drawing.png", True, False))
        self.assertEqual(len(result.stl), body["size_bytes"])

    def test_34_invalid_input(self):
        cases = [
            ({"width_mm": "0"}, "width_mm"),
            ({"width_mm": "1.2345"}, "width_mm"),
            ({"width_mm": None}, "width_mm"),
            ({"height_mm": "30"}, "height_mm"),
            ({"keep_aspect_ratio": "false"}, "height_mm"),
            ({"thickness_mm": ""}, "thickness_mm"),
            ({"auto_correct": "yes"}, "auto_correct"),
        ]
        for fields, field in cases:
            with self.subTest(fields=fields):
                status, body = post(fields)
                self.assertEqual(status, 422)
                self.assertEqual(body["detail"]["code"], "INVALID_INPUT")
                self.assertEqual(body["detail"]["field"], field)
        self.save.assert_not_called()

    def test_35_file_too_large(self):
        status, body = post(data=b"\x89PNG\r\n\x1a\n" + b"\0" * (5 * 1024 * 1024))
        self.assertEqual(status, 413)
        self.assertEqual(body["detail"]["code"], "FILE_TOO_LARGE")

    def test_36_unsupported_format(self):
        status, body = post(data=encode(frame(), "GIF"), filename="drawing.gif", kind="image/gif")
        self.assertEqual(status, 415)
        self.assertEqual(body["detail"]["code"], "UNSUPPORTED_FORMAT")

    def test_37_result_not_found(self):
        with mock.patch.object(conversions.storage, "read_conversion", return_value=None):
            status, _, content = request("GET", "/api/conversions/7/download")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(content)["detail"]["code"], "RESULT_NOT_FOUND")

    def test_38_storage_unavailable(self):
        self.save.side_effect = pymysql.OperationalError(2003, "Can't connect")
        status, body = post()
        self.assertEqual(status, 503)
        self.assertEqual(body["detail"]["code"], "STORAGE_UNAVAILABLE")
        with mock.patch.object(conversions.storage, "read_conversion", side_effect=OSError):
            status, _, _ = request("GET", "/api/conversions/7/download")
        self.assertEqual(status, 503)

    def test_39_auto_correct_option(self):
        status, plain = post({"auto_correct": "false"}, broken_ring())
        self.assertEqual(status, 201)
        status, fixed = post({"auto_correct": "true"}, broken_ring())
        self.assertEqual(status, 201)
        self.assertNotIn("AUTO_CORRECTED", {w["code"] for w in plain["warnings"]})
        self.assertIn("AUTO_CORRECTED", {w["code"] for w in fixed["warnings"]})

    def test_40_warnings_are_returned(self):
        pixels = frame(pad=60)
        for index in range(20):
            x, y = 6 + 10 * (index % 5), 6 + 10 * (index // 5)
            pixels[y : y + 2, x : x + 2] = 0
        status, body = post(data=encode(pixels))
        self.assertEqual(status, 201)
        self.assertEqual([w["code"] for w in body["warnings"]], ["NOISE_REMOVED"])
        self.assertEqual(set(body["warnings"][0]), {"code", "message"})
        self.assertIn("20개", body["warnings"][0]["message"])

    def test_42_request_without_auto_correct(self):
        with mock.patch.object(conversions, "convert_image", wraps=conversions.convert_image) as convert:
            status, body = post()
        self.assertEqual(status, 201)
        self.assertIs(convert.call_args.args[5], False)
        self.assertEqual(body["warnings"], [])

    def test_53_empty_drawing_is_422_not_500(self):
        dot = page(200, 200)
        dot[100, 100] = 0
        for auto in ("false", "true"):
            with self.subTest(auto=auto):
                status, body = post({"auto_correct": auto}, encode(dot))
                self.assertEqual(status, 422)
                self.assertEqual((body["detail"]["code"], body["detail"]["field"]), ("NO_CONTOUR", "file"))
                self.assertTrue(body["detail"]["message"])
        self.save.assert_not_called()

    def test_54_correction_limit_is_422(self):
        status, body = post({"width_mm": "0.001", "auto_correct": "true"})
        self.assertEqual(status, 422)
        self.assertEqual((body["detail"]["code"], body["detail"]["field"]), ("INVALID_INPUT", "auto_correct"))
        self.save.assert_not_called()


class Storage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.outputs = Path(folder.name) / "outputs"
        patcher = mock.patch.object(storage, "OUTPUT_DIR", self.outputs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_38b_failed_insert_leaves_no_file(self):
        from backend.conversion.outline import Conversion
        from decimal import Decimal

        result = Conversion(b"solid", Decimal(50), Decimal(40), Decimal(3))
        with mock.patch.object(storage, "connect", return_value=FakeConnection(fail_on_execute=True)):
            with self.assertRaises(pymysql.MySQLError):
                storage.save_conversion("a.png", result, True, False)
        self.assertEqual(list(self.outputs.iterdir()), [])

    def test_41_seven_day_rule_is_in_the_query(self):
        connection = FakeConnection(row=None)
        with mock.patch.object(storage, "connect", return_value=connection):
            self.assertIsNone(storage.read_conversion(5))
        sql, params = connection.executed[0]
        self.assertIn("UNIX_TIMESTAMP(created_at) > UNIX_TIMESTAMP() - %s", sql)
        self.assertEqual(params, (5, 168 * 60 * 60))

    def test_41b_download_reads_only_outputs(self):
        self.outputs.mkdir()
        (self.outputs / "a.stl").write_bytes(b"solid")
        with mock.patch.object(storage, "connect", return_value=FakeConnection(("outputs/a.stl", 5))):
            status, headers, content = request("GET", "/api/conversions/5/download")
        self.assertEqual((status, content), (200, b"solid"))
        self.assertEqual(headers["content-disposition"], 'attachment; filename="pretty3-5.stl"')
        for stored in ("../a.stl", "outputs/../a.stl", "C:/a.stl", "outputs/a.txt"):
            with mock.patch.object(storage, "connect", return_value=FakeConnection((stored, 5))):
                self.assertIsNone(storage.read_conversion(5))


if __name__ == "__main__":
    unittest.main()
