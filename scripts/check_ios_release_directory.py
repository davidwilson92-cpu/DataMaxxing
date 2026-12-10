"""Apply the same archive content gate to an unsigned CI Release build."""
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

from check_ios_archive import validate


if __name__ == '__main__':
    app = Path(sys.argv[1])
    if not app.is_dir() or app.suffix != '.app':
        raise SystemExit('Expected a built .app directory')
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / 'release.ipa'
        with ZipFile(output, 'w') as archive:
            for path in app.rglob('*'):
                if path.is_file():
                    archive.write(path, 'Payload/' + app.name + '/' + path.relative_to(app).as_posix())
        print(validate(output, *sys.argv[2:]))
