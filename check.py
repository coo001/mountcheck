"""Exercise the local demo from throwaway copies of the Relate store."""

from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin
from urllib.request import ProxyHandler, Request, build_opener


APP = Path(__file__).resolve().parent
BUNDLE = APP / "data" / "mountcheck.rl"
SERVER = [sys.executable, "-B", str(APP / "server.py")]
HTTP = build_opener(ProxyHandler({}))


@contextmanager
def running(store):
    with TemporaryDirectory() as directory:
        log_path = Path(directory) / "server.log"
        port_path = Path(directory) / "server.port"
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                [*SERVER, "--store", str(store), "--port", "0", "--port-file", str(port_path)],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 10
                while process.poll() is None and time.monotonic() < deadline:
                    if port_path.exists():
                        port_line = port_path.read_text(encoding="ascii")
                        if port_line.endswith("\n"):
                            yield f"http://127.0.0.1:{int(port_line)}"
                            return
                    time.sleep(0.05)
                status = process.poll()
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)

        reason = f"exit code {status}" if status is not None else "startup timed out after 10 seconds"
        output = log_path.read_text(encoding="utf-8", errors="backslashreplace")
        raise RuntimeError(f"Server did not start ({reason}).\n{output}")


def request(base, path, *, payload=None, expected=200, origin=None):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    body = None if payload is None else json.dumps(payload).encode()
    try:
        response = HTTP.open(Request(urljoin(base, path), data=body, headers=headers), timeout=10)
    except HTTPError as error:
        response = error
    with response:
        data = json.load(response)
        assert response.code == expected, (path, response.code, data)
        return data


def assessment(base, at="14:00", artwork="AD-01"):
    return request(base, "/api/assessment?" + urlencode({"at": at, "artwork": artwork}))


def case(data, case_id):
    return next(item for item in data["cases"] if item["id"] == case_id)


def refit_candidates(data):
    return [(item["source"], item["mount"], item["destination"], item["distance"], item["available"])
            for item in data["refit_candidates"]]


def store_command(store, action, expect_success=True):
    result = subprocess.run(
        [*SERVER, "--store", str(store), action],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        timeout=10,
    )
    assert (result.returncode == 0) == expect_success, (result.stdout, result.stderr)
    return result


def main():
    bundle_before = BUNDLE.read_bytes()
    move = {"at": "14:00", "artwork": "AD-01", "source": "B01", "destination": "B02", "mount": "M01"}
    with TemporaryDirectory() as directory:
        store = Path(directory) / "demo.rl"
        shutil.copyfile(BUNDLE, store)
        with running(store) as base:
            before = assessment(base)
            assert len(before["artworks"]) == 3 and len(before["cases"]) == 12
            assert (before["inventory_pick"], before["relate_pick"]) == ("B02", "B04")
            assert case(before, "B02")["mount_id"] == "M02" and not case(before, "B02")["evidence"]
            assert case(before, "B03")["bookings"][0]["ends"] == 900
            assert case(before, "B04")["evidence"] == "Mount inspection MI-04"
            summary = {loan["artwork"]: loan["inventory"] for loan in before["loan_summary"]}
            assert len(summary) == 3 and {pick["id"] for pick in summary.values()} == {"B02"}
            assert summary["Astral Dial"]["status"] == "unverified"
            folio_pick = summary["Indigo Folio"]
            seal_pick = summary["Harbor Seal"]
            assert (folio_pick["status"], folio_pick["observed"], folio_pick["threshold"]) == ("out_of_spec", 82, 50)
            assert (seal_pick["status"], seal_pick["observed"], seal_pick["threshold"]) == ("out_of_spec", 1, 3)
            assert assessment(base, "14:59")["relate_pick"] == "B04"
            assert assessment(base, "15:00")["relate_pick"] == "B03"
            assert assessment(base, "08:00")["relate_pick"] == "B03"

            folio = assessment(base, artwork="IF-02")
            assert folio["relate_pick"] == "B05" and len(folio["cases"]) == 12
            assert case(folio, "B05")["observed"] == 50 and case(folio, "B05")["meets_requirement"]
            assert case(folio, "B02")["status"] == "out_of_spec"
            assert case(folio, "B09")["status"] == "unverified"
            seal = assessment(base, artwork="HS-03")
            assert seal["relate_pick"] is None and len(seal["cases"]) == 12
            assert case(seal, "B10")["status"] == "reserved"
            assert seal["next_opening"] == {"case": "B10", "start": 960}
            request(base, "/api/brief?at=14:00&artwork=HS-03", expected=409)
            opening = assessment(base, "16:00", "HS-03")
            assert opening["relate_pick"] == "B10" and opening["next_opening"] is None

            assert [(refit["source"], refit["destination"], refit["mount"]) for refit in before["refits"]] == [
                ("B01", "B02", "M01"), ("B12", "B06", "M12")
            ]
            assert refit_candidates(before) == [
                ("B01", "M01", "B02", 4, True),
                ("B12", "M12", "B06", 22, True),
                ("B01", "M01", "B07", 25, False),
            ]
            assert refit_candidates(assessment(base, "15:59"))[-1][-1] is False
            assert refit_candidates(assessment(base, "16:00"))[-1][-1] is True
            request(base, "/api/assessment?at=14:00&at=15:00", expected=400)
            request(base, "/api/assessment?at=23:01", expected=400)
            request(base, "/api/assessment?artwork=unknown", expected=400)
            request(base, "/api/refit", payload=[], expected=400)
            request(base, "/api/refit", payload=move, origin="https://example.test", expected=403)
            request(base, "/api/refit", payload={**move, "destination": "B05"}, expected=409)
            request(base, "/api/refit", payload={**move, "destination": "B07"}, expected=409)
            assert assessment(base)["receipt"] is None

            after = request(base, "/api/refit", payload=move)
            receipt = after["receipt"]
            assert after["relate_pick"] == "B02" and after["start"] == before["start"]
            assert case(after, "B02")["mount_id"] == "M01" and case(after, "B02")["evidence"] == "Mount inspection MI-01"
            assert case(after, "B01")["mount_id"] is None
            assert refit_candidates(after) == [("B12", "M12", "B06", 22, True)]
            assert receipt["removed"] == "M02" and after["queries"][0]["label"] == "Commit the refit"
            assert (receipt["previous_pick"], receipt["previous_distance"]) == ("B04", 16)
            assert [loan["inventory"]["status"] for loan in after["loan_summary"]] == [
                "ready", "out_of_spec", "out_of_spec"
            ]
            with HTTP.open(urljoin(base, "/api/brief?at=14:00&artwork=AD-01"), timeout=10) as download:
                assert download.headers["Content-Disposition"] == 'attachment; filename="mountcheck-AD-01-B02.txt"'
                brief = download.read().decode("utf-8")
                assert "B02 · West alcove" in brief and "Mount inspection MI-01" in brief
                assert "M01 · B01 → B02" in brief and receipt["id"] in brief
            request(base, "/api/refit", payload=move, expected=409)
            assert assessment(base)["receipt"] == receipt
            locked = store_command(store, "--reset", expect_success=False)
            assert "locked" in locked.stderr.lower(), locked.stderr

        with running(store) as base:
            reopened = assessment(base)
            assert reopened["receipt"] == receipt and reopened["relate_pick"] == "B02"
            assert case(reopened, "B01")["mount_id"] is None

        store_command(store, "--reset")
        with running(store) as base:
            reset = assessment(base)
            assert reset["receipt"] is None and reset["relate_pick"] == "B04"
            assert refit_candidates(reset) == refit_candidates(before)
            assert case(reset, "B01")["mount_id"] == "M01" and case(reset, "B02")["mount_id"] == "M02"
            alternate = request(base, "/api/refit", payload={**move, "at": "16:00", "destination": "B07"})
            assert alternate["receipt"]["removed"] is None and case(alternate, "B07")["status"] == "ready"

        rebuilt = store.with_name("rebuilt.rl")
        store_command(rebuilt, "--init")
        store_command(rebuilt, "--init", expect_success=False)
        with running(rebuilt) as base:
            data = assessment(base)
            assert data["relate_pick"] == "B04" and data["receipt"] is None
            assert refit_candidates(data) == refit_candidates(before)
            farther = request(base, "/api/refit", payload={**move, "source": "B12", "destination": "B06", "mount": "M12"})
            assert case(farther, "B06")["status"] == "ready" and case(farther, "B06")["mount_id"] == "M12"
            assert farther["relate_pick"] == "B04"

    assert BUNDLE.read_bytes() == bundle_before
    print("MountCheck OK: 3 artworks, 12 cases, 3 ranked refits, B04 to B02 at 14:00, restart and reset verified")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
