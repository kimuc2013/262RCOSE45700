from pathlib import Path
import httpx
from starlette.testclient import TestClient
from academic_mcp.dashboard_static import read_static
from academic_mcp.server import create_server
from academic_mcp.telemetry import Telemetry
from test_service import service  # noqa: F401


def test_export_can_only_serve_index_or_contained_next_assets(tmp_path, monkeypatch):
    monkeypatch.setattr('academic_mcp.dashboard_static.EXPORT_ROOT', tmp_path)
    (tmp_path/'index.html').write_text('<main>safe</main>')
    (tmp_path/'_next').mkdir()
    (tmp_path/'_next'/'app.js').write_text('console.log(1)')
    outside=tmp_path.parent/'credential.txt';outside.write_text('private')
    (tmp_path/'_next'/'symlink.js').symlink_to(outside)
    assert read_static('index.html')[1]=='text/html'
    assert read_static('_next/app.js')[0]==b'console.log(1)'
    for path in ('../credential.txt','_next/../../credential.txt','_next\\app.js','_next/./app.js','credential.txt','_next/symlink.js','_next/missing.js'):
        assert read_static(path) is None


def test_next_export_assets_are_public_but_metrics_remain_owner_only(service, tmp_path, monkeypatch):
    service.telemetry=Telemetry(tmp_path/'metrics.sqlite3')
    monkeypatch.setattr('academic_mcp.server.build_service',lambda:service)
    monkeypatch.delenv('ANSWER_MODEL',raising=False)
    root=Path(__file__).parents[1]/'src/academic_mcp/dashboard_assets/next'
    asset=next(root.glob('_next/static/chunks/*.js'))
    try:
        with TestClient(create_server().streamable_http_app()) as client:
            page=client.get('/ops/');assert page.status_code==200
            assert 'data-dashboard-framework="next-static-arc"' in page.text
            response=client.get('/ops/'+asset.relative_to(root).as_posix())
            assert response.status_code==200 and 'javascript' in response.headers['content-type']
            assert response.headers['x-content-type-options']=='nosniff'
            assert client.get('/ops/api/metrics').status_code==401
            assert client.get('/ops/api/requests').status_code==401
            assert client.get('/ops/_next/%2e%2e/%2e%2e/pyproject.toml').status_code==404
            missing = tmp_path/'missing-export'
            monkeypatch.setattr('academic_mcp.dashboard_static.EXPORT_ROOT', missing)
            assert client.get('/ops').status_code == 503
            assert client.get('/ops').json() == {'error': 'dashboard_not_built'}
    finally:service.close()
