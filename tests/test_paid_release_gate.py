import pytest

from scripts.check_paid_release import validate


def configuration(**changes):
    return dict(enabled=True, native_billing=True, subscription_required=True,
                sandbox_billing=False, review_sandbox_billing=True,
                integration_checks={k: True for k in ('generation','recovery','instagram','facebook','x','tiktok')}) | changes


def test_missing_staging_services_warn_and_block_public_archive(monkeypatch):
    from nova.mobile_shell import integration_checks
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://staging.example.test')
    monkeypatch.setenv('X_OAUTH2_CLIENT_ID', 'fixture')
    monkeypatch.setenv('X_OAUTH2_REDIRECT_URI', 'https://elsewhere.example.test/callback/x')
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('SMTP_HOST', raising=False)
    checks = integration_checks()
    assert not checks['x'] and not checks['generation'] and not checks['recovery']
    assert set(checks.values()) <= {True, False}
    assert 'INCOMPLETE test services' in validate(configuration(sandbox_billing=True, integration_checks=checks), 'sandbox')
    with pytest.raises(ValueError, match='generation'):
        validate(configuration(integration_checks=checks), 'production')
    monkeypatch.delenv('X_OAUTH2_REDIRECT_URI')
    assert integration_checks()['x']


def test_public_candidate_requires_review_compatibility_and_production_billing():
    assert 'device acceptance' in validate(configuration(), 'production')
    for changes in ({'review_sandbox_billing': False}, {'review_sandbox_billing': None},
                    {'sandbox_billing': True}, {'native_billing': False},
                    {'subscription_required': False}, {'enabled': False}):
        with pytest.raises(ValueError):
            validate(configuration(**changes), 'production')


def test_internal_sandbox_does_not_require_production_review_account_configuration():
    config = configuration(sandbox_billing=True)
    del config['review_sandbox_billing']
    assert validate(config, 'sandbox').startswith('sandbox')
    with pytest.raises(ValueError):
        validate(config, 'production')


def test_readiness_flags_require_real_booleans_and_complete_configuration():
    for key in ('enabled', 'native_billing', 'subscription_required',
                'sandbox_billing', 'review_sandbox_billing'):
        for value in ('true', 'false', 1, 0, None):
            with pytest.raises(ValueError):
                validate(configuration(**{key: value}), 'production')
    with pytest.raises(ValueError):
        validate({}, 'production')
    with pytest.raises(ValueError):
        validate([], 'production')
    with pytest.raises(ValueError):
        validate(configuration(), 'unknown')
