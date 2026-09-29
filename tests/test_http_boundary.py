import pytest
from test_mvp import make_client


@pytest.mark.parametrize(
    "headers,status",
    [
        ({"Host": "evil.example"}, 403),
        ({"Host": "localhost.evil.example"}, 403),
        ({"Origin": "https://evil.example"}, 403),
        ({"Origin": "null"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Host": "localhost:bad"}, 400),
        ({"Host": "localhost@evil.example"}, 403),
    ],
)
def test_remote_host_or_origin_rejected(tmp_path, headers, status):
    with make_client(tmp_path) as client:
        response = client.get("/healthz", headers=headers)
        assert response.status_code == status


@pytest.mark.parametrize(
    "body",
    [
        '{"name":"one","name":"two"}',
        '{"value":NaN}',
        '{"value":1e999}',
        '{"value":Infinity}',
        "{oops",
    ],
)
def test_invalid_json_rejected_before_schema_parsing(tmp_path, body):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/v1/setup/bootstrap", content=body, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 400, response.text


def test_raw_size_limit_is_applied_before_json_parse(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/v1/setup/bootstrap",
            content=b"x" * 2097153,
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413


def test_content_type_and_encoding_boundaries(tmp_path):
    with make_client(tmp_path) as client:
        assert client.post("/api/v1/setup/bootstrap", content="{}").status_code == 415
        assert (
            client.post(
                "/api/v1/setup/bootstrap",
                content="{}",
                headers={"Content-Encoding": "gzip", "Content-Type": "application/json"},
            ).status_code
            == 415
        )


def test_local_browser_assets_and_security_headers(tmp_path):
    with make_client(tmp_path) as client:
        home = client.get("/", headers={"Origin": "http://testserver"})
        assert home.status_code == 200
        assert "Observability workspace" in home.text
        assert "\u2192" in home.text and "\u2197" in home.text
        assert "\u00e2\u20ac" not in home.text and "\u00e2\u2020" not in home.text
        assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
        assert home.headers["cache-control"] == "no-store"
        script = client.get("/assets/app.js")
        assert script.status_code == 200 and "reviewConflict" in script.text
        assert script.headers["x-content-type-options"] == "nosniff"
