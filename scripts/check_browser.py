"""Real browser + HTTP smoke tests. Uses a new temporary database, never data/e14.db."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    project = Path(__file__).resolve().parents[1]
    checks = []
    errors = []
    server = None
    with tempfile.TemporaryDirectory(prefix="e14-browser-") as temporary:
        env = os.environ.copy()
        env["OBS_DATA_DIR"] = temporary
        env["OBS_DATABASE_URL"] = "sqlite:///" + str(Path(temporary) / "browser.db")
        env["OBS_ALLOW_NOTIFICATIONS"] = "0"
        env["PYTHONPATH"] = str(project)
        env["PYTHONIOENCODING"] = "utf-8"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"

        def passed(name):
            checks.append(name)
            print("PASS " + name, flush=True)

        def request(path, method="GET", body=None, token=None, version=None):
            headers = {}
            if body is not None:
                headers["Content-Type"] = "application/json"
            if token:
                headers["Authorization"] = "Bearer " + token
            if version:
                headers["If-Match"] = f'"v{version}"'
            req = urllib.request.Request(
                origin + path,
                data=None if body is None else json.dumps(body).encode(),
                headers=headers,
                method=method,
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())

        def signin(page, bootstrap=False):
            page.goto(origin, wait_until="domcontentloaded")
            page.get_by_label("Email", exact=True).fill("learner@example.com")
            page.get_by_label("Password", exact=True).fill("workshop-password")
            if bootstrap:
                page.get_by_text("First run: create the first organization", exact=True).click()
                page.get_by_label("Create the first organization", exact=True).check()
            page.get_by_role("button", name="Open workspace", exact=True).click()
            expect(page.locator("#workspace")).to_be_visible(timeout=30000)
            expect(page.locator("#status")).to_have_text("Workspace opened.", timeout=30000)

        def resource(page, name):
            page.get_by_role("navigation").get_by_role("button", name=name, exact=True).click()
            expect(page.locator("#list-title")).to_have_text(name)
            expect(page.locator("#refresh")).to_be_enabled(timeout=30000)

        def saved(page):
            expect(page.locator("#status")).to_have_text("Record saved.", timeout=30000)

        try:
            with (output / "server.log").open("w", encoding="utf-8") as log:
                server = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                    ],
                    cwd=project,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                (output / "process.json").write_text(
                    json.dumps({"pid": server.pid, "port": port}), encoding="utf-8"
                )
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise RuntimeError("Server exited; inspect server.log")
                    try:
                        if request("/healthz")[0] == 200:
                            break
                    except (OSError, urllib.error.URLError):
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("Server did not become ready")
                with sync_playwright() as playwright:
                    launch = {"headless": True}
                    if os.getenv("ASTRA_BROWSER_EXECUTABLE"):
                        launch["executable_path"] = os.environ["ASTRA_BROWSER_EXECUTABLE"]
                    browser = playwright.chromium.launch(**launch)
                    try:
                        context = browser.new_context(viewport={"width": 1440, "height": 1000})
                        page = context.new_page()
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.on("dialog", lambda dialog: dialog.accept())
                        signin(page, bootstrap=True)
                        passed(
                            "Bootstrap through the browser creates an authenticated organization"
                        )
                        assert (
                            page.evaluate(
                                "Object.keys(localStorage).length + Object.keys(sessionStorage).length"
                            )
                            == 0
                        )
                        assert not context.cookies()
                        passed("Session token is absent from browser storage and cookies")
                        resource(page, "Dashboards")
                        page.locator("#field-name").fill("Operations")
                        page.locator("#field-description").fill("Original description")
                        page.get_by_role("button", name="Create record", exact=True).click()
                        saved(page)
                        expect(page.locator("#revision")).to_have_text("Version 1")
                        passed("Browser creates a persisted dashboard")
                        code, login = request(
                            "/api/v1/auth/login",
                            "POST",
                            {
                                "org_slug": "workshop",
                                "email": "learner@example.com",
                                "password": "workshop-password",
                            },
                        )
                        assert code == 200
                        token = login["token"]
                        code, records = request("/api/v1/dashboards", token=token)
                        assert code == 200 and records[0]["name"] == "Operations"
                        record_id = records[0]["id"]
                        other = context.new_page()
                        other.on("pageerror", lambda error: errors.append(str(error)))
                        other.on("dialog", lambda dialog: dialog.accept())
                        signin(other)
                        resource(other, "Dashboards")
                        other.locator("#records button").first.click()
                        expect(other.locator("#revision")).to_have_text("Version 1")
                        page.locator("#field-name").fill("First editor")
                        page.get_by_role("button", name="Save changes", exact=True).click()
                        saved(page)
                        other.locator("#field-name").fill("Second editor")
                        other.locator("#field-description").fill("Independent description")
                        other.get_by_role("button", name="Save changes", exact=True).click()
                        expect(other.locator("#conflict")).to_be_visible(timeout=30000)
                        expect(other.locator("#field-name")).to_have_value("Second editor")
                        assert (
                            request(f"/api/v1/dashboards/{record_id}", token=token)[1]["name"]
                            == "First editor"
                        )
                        passed("Real two-tab stale update is rejected and draft retained")
                        other.locator("#conflict-fields select").select_option("mine")
                        other.get_by_role(
                            "button", name="Apply reviewed merge to form", exact=True
                        ).click()
                        expect(other.locator("#field-description")).to_have_value(
                            "Independent description"
                        )
                        other.get_by_role("button", name="Save changes", exact=True).click()
                        saved(other)
                        current = request(f"/api/v1/dashboards/{record_id}", token=token)[1]
                        assert (
                            current["name"] == "Second editor"
                            and current["description"] == "Independent description"
                            and current["version"] == 3
                        )
                        passed("Explicit conflict resolution and independent field merge persist")
                        page.close()
                        page = other
                        page.locator("#field-panels").fill("{bad json")
                        page.get_by_role("button", name="Save changes", exact=True).click()
                        expect(page.locator("#status")).to_contain_text("must contain valid JSON")
                        assert (
                            request(f"/api/v1/dashboards/{record_id}", token=token)[1]["version"]
                            == 3
                        )
                        page.locator("#field-panels").fill("[]")
                        passed("Invalid JSON leaves the saved record unchanged")
                        for name in ["<img src=x onerror=alert(1)>"] + [
                            f"Extra {index}" for index in range(20)
                        ]:
                            assert (
                                request("/api/v1/dashboards", "POST", {"name": name}, token)[0]
                                == 200
                            )
                        page.get_by_role("button", name="Refresh list", exact=True).click()
                        expect(page.locator("#count")).to_have_text(
                            "22 records in this organization"
                        )
                        assert page.locator("#records img").count() == 0
                        page.get_by_role("button", name="Next", exact=True).click()
                        expect(page.locator("#page-label")).to_have_text("Page 2")
                        expect(page.locator("#records button")).to_have_count(2)
                        passed("Pagination reads bounded pages and stored markup renders as text")
                        page.locator("#operation").select_option("logs-ingest")
                        page.get_by_role("button", name="Run request", exact=True).click()
                        expect(page.locator("#explorer-result")).to_contain_text(
                            '"accepted": 1', timeout=30000
                        )
                        page.locator("#operation").select_option("logs-search")
                        page.get_by_role("button", name="Run request", exact=True).click()
                        expect(page.locator("#explorer-result")).to_contain_text(
                            "Workshop request completed", timeout=30000
                        )
                        passed(
                            "Telemetry ingestion and search run through the real browser and SQLite"
                        )
                        page.screenshot(path=str(output / "desktop.png"), full_page=True)
                        page.set_viewport_size({"width": 390, "height": 844})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        page.screenshot(path=str(output / "mobile.png"), full_page=True)
                        passed("Desktop and narrow layouts render without horizontal overflow")
                        page.get_by_role("button", name="Delete record", exact=True).click()
                        expect(page.locator("#status")).to_have_text(
                            "Record deleted.", timeout=30000
                        )
                        assert request(f"/api/v1/dashboards/{record_id}", token=token)[0] == 404
                        passed("Revision-protected browser delete removes the persisted dashboard")
                        page.get_by_role("button", name="Sign out", exact=True).click()
                        expect(page.locator("#access")).to_be_visible(timeout=30000)
                        signin(page)
                        page.reload()
                        expect(page.locator("#access")).to_be_visible()
                        passed("Logout and reload clear the in-memory browser session")
                        assert not errors, errors
                        passed("No unhandled browser JavaScript exceptions")
                    finally:
                        browser.close()
        except BaseException:
            (output / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
        finally:
            if server and server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=10)
            (output / "result.json").write_text(
                json.dumps(
                    {
                        "passed": len(checks) == 12 and not errors,
                        "checks": checks,
                        "browserErrors": errors,
                        "serverStopped": server is None or server.poll() is not None,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )


if __name__ == "__main__":
    main()
