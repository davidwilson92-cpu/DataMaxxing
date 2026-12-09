"""Fail closed before archiving against an unprepared billing deployment."""
import json
import sys


def validate(config, environment):
    if environment not in {'sandbox', 'production'}:
        raise ValueError('Expected sandbox or production release environment')
    if not isinstance(config, dict):
        raise ValueError('Native configuration must be an object')
    required = ('enabled', 'native_billing', 'subscription_required')
    if any(config.get(key) is not True for key in required):
        raise ValueError('Native sessions, Apple billing and subscription enforcement must be ready')
    if config.get('sandbox_billing') is not (environment == 'sandbox'):
        raise ValueError('Backend billing environment does not match the archive workflow')
    if environment == 'production' and config.get('review_sandbox_billing') is not True:
        raise ValueError('Production must support isolated App Review sandbox accounts')
    return f'{environment} billing configuration ready; device acceptance is still required'


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: check_paid_release.py sandbox|production < native-config.json')
    print(validate(json.load(sys.stdin), sys.argv[1]))
