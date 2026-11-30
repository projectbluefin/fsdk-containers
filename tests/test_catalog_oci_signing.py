"""Exercise publication of independently annotated image indexes offline."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github/workflows/oci-images.yml').read_text())
STEPS = WORKFLOW['jobs']['manifest']['steps']


class PublishSigningTests(unittest.TestCase):
    def publish(self, point_exists):
        step = next(s for s in STEPS if s.get('id') == 'resolve-digest')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            scripts = {
                'just': 'printf "26.08\\n26.08.4\\n"',
                'skopeo': '''
ref="${!#}"
if [[ "$*" == *--config* ]]; then
  echo '{"config":{"Labels":{"org.opencontainers.image.description":"test"}}}'
elif [[ "$*" == *--no-tags* && "$ref" == docker://ghcr.io/example/base:26.08.4 ]]; then
  [[ "$POINT_EXISTS" == yes ]]
elif [[ "$ref" == *base:26.08.4 ]]; then
  echo '{"Digest":"sha256:point"}'
else
  echo '{"Digest":"sha256:rolling"}'
fi
''',
                'docker': 'echo "docker $*" >> "$LOG"',
                'cosign': 'echo "cosign $*" >> "$LOG"',
                'oras': '''echo "oras $*" >> "$LOG"
if [[ "$*" == *sha256:point* ]]; then echo '{"digest":"sha256:point-sbom"}'; else echo '{"digest":"sha256:rolling-sbom"}'; fi''',
            }
            for name, script in scripts.items():
                tool = path / name
                tool.write_text('#!/bin/bash\nset -eu\n' + script + '\n')
                tool.chmod(0o755)
            (path / 'base.spdx.json').write_text('{}')
            output, log = path / 'output', path / 'log'
            output.touch()
            log.touch()
            result = subprocess.run(['bash', '-c', step['run']], cwd=tmp, text=True,
                                    capture_output=True, env={**os.environ,
                'PATH': tmp + ':' + os.environ['PATH'], 'BUILD_IMAGE_REGISTRY': 'ghcr.io/example',
                'IMAGE': 'base', 'ACTOR': 'test', 'GH_TOKEN': 'test',
                'GITHUB_OUTPUT': str(output), 'LOG': str(log),
                'POINT_EXISTS': 'yes' if point_exists else 'no'})
            self.assertEqual(result.returncode, 0, result.stderr)
            return output.read_text(), log.read_text()

    def test_signs_and_attaches_to_both_new_indexes(self):
        output, log = self.publish(False)
        self.assertIn('digest=sha256:rolling\n', output)
        self.assertIn('second_digest=sha256:point\n', output)
        for digest in ('rolling', 'point'):
            self.assertIn(f'cosign sign -y ghcr.io/example/base@sha256:{digest}\n', log)
            self.assertIn(f'ghcr.io/example/base@sha256:{digest} base.spdx.json', log)
            self.assertIn(f'cosign sign -y ghcr.io/example/base@sha256:{digest}-sbom\n', log)

    def test_existing_immutable_point_is_not_republished(self):
        output, log = self.publish(True)
        self.assertIn('digest=sha256:rolling\n', output)
        self.assertNotIn('second_digest=', output)
        self.assertNotIn('sha256:point', log)
        self.assertNotIn('-t ghcr.io/example/base:26.08.4', log)


if __name__ == '__main__':
    unittest.main()
