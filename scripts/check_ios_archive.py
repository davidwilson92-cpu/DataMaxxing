"""Validate the exported iPhone beta metadata before sending it to Apple."""
import plistlib
import sys
from pathlib import Path
from zipfile import ZipFile


def validate(path, expected_server='https://zova-social.com'):
    if expected_server not in {'https://zova-social.com','https://zova-social-paid-staging.onrender.com'}:
        raise ValueError('Unexpected Zova server')
    with ZipFile(path) as archive:
        names = archive.namelist()
        info_names = [name for name in names if name.startswith('Payload/') and name.count('/') == 2 and name.endswith('.app/Info.plist')]
        if len(info_names) != 1:
            raise ValueError('Expected one iPhone application')
        info = plistlib.loads(archive.read(info_names[0]))
        expected = {
            'CFBundleIdentifier': 'com.zovasocial.app',
            'UIDeviceFamily': [1],
            'ZovaServerURL': expected_server,
            'ITSAppUsesNonExemptEncryption': False,
        }
        for key, value in expected.items():
            if info.get(key) != value:
                raise ValueError(f'Unexpected {key} in beta archive')
        if 'ZovaPurchaseControl' in info:
            raise ValueError('Obsolete purchase control must not ship')
        forbidden = ('.storekit', '.xctest', '.p8', '.env', 'fixture', 'purchasecontrol', 'purchasechecks')
        if any(any(part in name.lower() for part in forbidden) for name in names):
            raise ValueError('Test configuration, credentials or diagnostics packaged in archive')
        executable = info.get('CFBundleExecutable')
        if executable:
            data = archive.read(info_names[0].replace('Info.plist', executable))
            needles = [b'Apple-only purchase test', b'TestFlight purchase checks', b'--isolated-purchase-control', b'creator@example.test', b'--native-fixture']
            if expected_server == 'https://zova-social.com':
                needles.append(b'zova-social-paid-staging.onrender.com')
            if any(value in data for value in needles):
                raise ValueError('Diagnostic, fixture or staging strings in release executable')
        if info.get('NSAppTransportSecurity', {}).get('NSAllowsArbitraryLoads'):
            raise ValueError('Arbitrary network loads are forbidden')
        for key in ('NSCameraUsageDescription', 'NSMicrophoneUsageDescription', 'NSPhotoLibraryUsageDescription'):
            if not isinstance(info.get(key), str) or not info[key].strip():
                raise ValueError(f'Missing {key}')
        manifest_path = info_names[0].replace('Info.plist', 'PrivacyInfo.xcprivacy')
        privacy = plistlib.loads(archive.read(manifest_path))
        if privacy.get('NSPrivacyTracking') is not False:
            raise ValueError('Unexpected tracking configuration')
    return 'iPhone identity, device family, privacy and HTTPS metadata verified'


if __name__ == '__main__':
    print(validate(Path(sys.argv[1]), *sys.argv[2:]))
