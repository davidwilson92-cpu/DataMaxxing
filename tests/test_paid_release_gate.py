import pytest

from scripts.check_paid_release import validate


def configuration(**changes):
    return dict(enabled=True, native_billing=True, subscription_required=True,
                sandbox_billing=False, review_sandbox_billing=True) | changes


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
