import json
from pathlib import Path
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from app.main import create_app
from app.settings import PROJECT_ROOT, Settings


def test_single_worker_environment_configuration(tmp_path, monkeypatch):
    import pytest
    from pydantic import ValidationError
    config = tmp_path / 'worker.env'
    config.write_text('ZB_TASK_CONCURRENCY=1\n')
    monkeypatch.delenv('ZB_TASK_CONCURRENCY', raising=False)
    assert Settings(_env_file=config).task_concurrency == 1
    monkeypatch.setenv('ZB_TASK_CONCURRENCY', '1')
    assert Settings(_env_file=None).task_concurrency == 1
    monkeypatch.setenv('ZB_TASK_CONCURRENCY', '2')
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_health_and_capabilities_match_design(tmp_path):
    settings = Settings(_env_file=None, storage_dir=tmp_path / 'storage', database_url=f'sqlite:///{tmp_path}/app.db')
    client = TestClient(create_app(settings))
    schema = json.loads((PROJECT_ROOT / 'docs/current/contracts/domain.schema.json').read_text())
    for path, name in [('health', 'Health'), ('capabilities', 'Capabilities')]:
        response = client.get('/api/v1/' + path)
        assert response.status_code == 200
        Draft202012Validator({**schema, '$ref': f'#/$defs/{name}'}).validate(response.json())
    caps = client.get('/api/v1/capabilities').json()
    assert caps['storage'] == caps['database'] == 'available'
    assert caps['is_simulated'] is True
    assert caps['parser_pdf'] == 'available'
    for key in ['ocr', 'workflow_api']:
        assert caps[key] == 'unavailable'


def test_paths_and_root_env_are_cwd_independent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = Settings(_env_file=None)
    assert settings.storage_dir == PROJECT_ROOT / 'var/storage'
    assert settings.database_url == 'sqlite:///' + str(PROJECT_ROOT / 'var/zhb.db')
    env = tmp_path / 'config.env'
    env.write_text('ZB_AI_PROVIDER=internal_model\nZB_MODEL_API_KEY=private-test-key\n')
    configured = Settings(_env_file=env)
    assert configured.ai_provider == 'internal_model'
    assert 'private-test-key' not in repr(configured)
    assert Settings.model_config['env_file'] == PROJECT_ROOT / '.env'


def test_real_provider_never_falls_back_or_leaks_secrets(tmp_path):
    for provider in ['haier_workflow', 'internal_model']:
        settings = Settings(_env_file=None, ai_provider=provider, workflow_api_key='secret-value', storage_dir=tmp_path, database_url='sqlite:///:memory:')
        response = TestClient(create_app(settings)).get('/api/v1/capabilities')
        assert response.json()['ai_provider'] == provider
        assert response.json()['is_simulated'] is False
        assert response.json()['workflow_api'] == 'unavailable'
        assert 'secret-value' not in response.text


def test_unwritable_storage_and_invalid_db_are_unavailable(tmp_path):
    occupied = tmp_path / 'file'
    occupied.write_text('preserve')
    settings = Settings(_env_file=None, storage_dir=occupied, database_url=f'sqlite:///{occupied}/bad.db')
    client = TestClient(create_app(settings))
    caps = client.get('/api/v1/capabilities').json()
    assert caps['storage'] == caps['database'] == 'unavailable'
    assert client.get('/api/v1/health').json()['status'] == 'ok'
    assert occupied.read_text() == 'preserve'


def test_cors_and_openapi():
    client = TestClient(create_app(Settings(_env_file=None)))
    response = client.options('/api/v1/health', headers={'Origin': 'http://localhost:5173', 'Access-Control-Request-Method': 'GET'})
    assert response.headers['access-control-allow-origin'] == 'http://localhost:5173'
    assert set(client.get('/openapi.json').json()['paths']) == {'/api/v1/health', '/api/v1/capabilities', '/api/v1/projects', '/api/v1/projects/{project_id}', '/api/v1/jobs/{job_id}', '/api/v1/jobs/{job_id}/retry', '/api/v1/projects/{project_id}/files', '/api/v1/files/{file_id}', '/api/v1/files/{file_id}/content', '/api/v1/files/{file_id}/markdown', '/api/v1/files/{file_id}/layout-pdf', '/api/v1/files/{file_id}/pages/{page_index}', '/api/v1/files/{file_id}/parse', '/api/v1/projects/{project_id}/requirement-extractions', '/api/v1/projects/{project_id}/requirements', '/api/v1/projects/{project_id}/checklist', '/api/v1/projects/{project_id}/requirement-board', '/api/v1/projects/{project_id}/requirement-board/export', '/api/v1/projects/{project_id}/reviews/batch', '/api/v1/requirements/{requirement_id}', '/api/v1/projects/{project_id}/reviews', '/api/v1/projects/{project_id}/material-extractions', '/api/v1/projects/{project_id}/material-extractions/{job_id}/folders/{folder_index}/retry', '/api/v1/projects/{project_id}/materials', '/api/v1/materials/{material_id}/classification', '/api/v1/materials/{material_id}/corrections', '/api/v1/materials/{material_id}/confirmations', '/api/v1/projects/{project_id}/material-profile', '/api/v1/projects/{project_id}/material-groups', '/api/v1/projects/{project_id}/evidence-manifest/c02', '/api/v1/projects/{project_id}/material-classification', '/api/v1/projects/{project_id}/verifications', '/api/v1/projects/{project_id}/checks', '/api/v1/projects/{project_id}/supplements', '/api/v1/supplements/{operation_id}', '/api/v1/projects/{project_id}/activity', '/api/v1/projects/{project_id}/sources/{block_id}', '/api/v1/tender-intakes', '/api/v1/projects/{project_id}/tender-intake', '/api/v1/projects/{project_id}/tender-intake/resume'}
