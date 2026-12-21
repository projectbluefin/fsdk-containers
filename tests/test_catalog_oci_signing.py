"""Exercise staged image-index publication without contacting a registry."""
import hashlib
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
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        scripts = {
            'just': 'printf "26.08\\n26.08.4\\n"',
            'skopeo': '''
echo "skopeo $*" >> "$LOG"
ref="${!#}"
if [[ "$*" == *--config* ]]; then
  if [[ "$ref" == *:26.08.4 ]]; then revision=old; else revision=current; fi
  printf '{"config":{"Labels":{"org.opencontainers.image.description":"test","org.opencontainers.image.revision":"%s"}}}\\n' "$revision"
elif [[ "$*" == *--raw* ]]; then
  echo "$ref"
elif [[ "$*" == *--no-tags* && "$ref" == docker://ghcr.io/example/base:26.08.4 ]]; then
  test -f "$POINT"
elif [[ "$*" == *--no-tags* && "$ref" == docker://ghcr.io/example/base:staging-x86_64 ]]; then
  printf '{"Digest":"sha256:staging-x86_64"}\\n'
elif [[ "$*" == *--no-tags* && "$ref" == docker://ghcr.io/example/base:staging-aarch64 ]]; then
  printf '{"Digest":"sha256:staging-aarch64"}\\n'
fi
''',
            'docker': '''echo "docker $*" >> "$LOG"
printf '%s\\n' "$*"''',
            'cosign': '''echo "cosign $*" >> "$LOG"
if [[ "$*" == *-sbom* ]]; then stage=sbom-sign; else stage=image-sign; fi
count_file="$STATE-$stage"
count=0
[[ ! -f "$count_file" ]] || read -r count < "$count_file"
count=$((count + 1))
echo "$count" > "$count_file"
[[ "${FAIL:-}" != "$stage" && "${FAIL:-}" != "$stage-$count" ]]''',
            'oras': '''echo "oras $*" >> "$LOG"
if [[ "$1" == attach ]]; then
  count_file="$STATE-attach"
  count=0
  [[ ! -f "$count_file" ]] || read -r count < "$count_file"
  count=$((count + 1))
  echo "$count" > "$count_file"
  [[ "${FAIL:-}" != attach && "${FAIL:-}" != "attach-$count" ]] || exit 1
  echo '{"digest":"sha256:test-sbom"}'
elif [[ "$1" == tag && "${!#}" == 26.08.4 ]]; then
  touch "$POINT"
fi''',
        }
        for name, script in scripts.items():
            tool = self.path / name
            tool.write_text('#!/bin/bash\nset -eu\n' + script + '\n')
            tool.chmod(0o755)
        # Steps run from this directory and call scripts/retry-backoff.sh; run
        # the command once so a modelled failure stays a failure without sleeps.
        retry = self.path / 'scripts' / 'retry-backoff.sh'
        retry.parent.mkdir()
        retry.write_text('#!/bin/bash\nexec "$@"\n')
        retry.chmod(0o755)
        (self.path / 'base.spdx.json').write_text('{}')
        self.output = self.path / 'output'
        self.log = self.path / 'log'
        self.point = self.path / 'point'
        self.log.touch()

    def run_step(self, step, env):
        return subprocess.run(['bash', '-c', step['run']], cwd=self.path,
                              text=True, capture_output=True, env=env)

    def publish(self, fail=''):
        self.output.write_text('')
        for state in self.path.glob('state-*'):
            state.unlink()
        env = {**os.environ, 'PATH': str(self.path) + ':' + os.environ['PATH'],
               'BUILD_IMAGE_REGISTRY': 'ghcr.io/example', 'IMAGE': 'base',
               'ACTOR': 'test', 'GH_TOKEN': 'test', 'GITHUB_OUTPUT': str(self.output),
               'LOG': str(self.log), 'POINT': str(self.point), 'STATE': str(self.path / 'state'),
               'FAIL': fail}
        resolve = next(s for s in STEPS if s.get('id') == 'resolve-digest')
        result = self.run_step(resolve, env)
        outputs = dict(line.split('=', 1) for line in self.output.read_text().splitlines())
        if result.returncode:
            return False, outputs

        # Model the external actions as separate failure points, using their
        # actual ordering, conditions and subject digest wiring from the workflow.
        attestations = [s for s in STEPS if s.get('uses', '').startswith('actions/attest@')]
        tag_step = next(s for s in STEPS if s.get('name') == 'Tag signed and attested indexes')
        self.assertEqual(len(attestations), 4)
        self.assertLess(STEPS.index(resolve), STEPS.index(attestations[0]))
        for i in range(3):
            self.assertLess(STEPS.index(attestations[i]), STEPS.index(attestations[i + 1]))
        self.assertLess(STEPS.index(attestations[-1]), STEPS.index(tag_step))
        for number, (step, key) in enumerate(zip(attestations[:2], ('digest', 'second_digest')), 1):
            self.assertIn(f'outputs.{key}', step['if'])
            self.assertIn(f'outputs.{key}', step['with']['subject-digest'])
            if outputs.get(key):
                with self.log.open('a') as log:
                    log.write(f'attest {outputs[key]}\n')
                if fail == f'attest-{number}':
                    return False, outputs
        for step, key in zip(attestations[2:], ('digest', 'second_digest')):
            self.assertIn(f'outputs.{key}', step['if'])
            self.assertIn(f'outputs.{key}', step['with']['subject-digest'])
            self.assertEqual(step['with'].get('sbom-path'), '${{ inputs.image }}.spdx.json')
            self.assertTrue(step['with'].get('push-to-registry'))
        env.update(REPO='ghcr.io/example/base', DIGEST=outputs.get('digest', ''),
                   TAG=outputs.get('tag', ''), SECOND_DIGEST=outputs.get('second_digest', ''),
                   SECOND_TAG=outputs.get('second_tag', ''))
        result = self.run_step(tag_step, env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return True, outputs

    def test_success_signs_and_attests_before_tagging(self):
        success, outputs = self.publish()
        self.assertTrue(success)
        self.assertEqual(outputs['tag'], '26.08')
        self.assertEqual(outputs['second_tag'], '26.08.4')
        log = self.log.read_text()
        for key in ('digest', 'second_digest'):
            digest = outputs[key]
            self.assertIn(f'cosign sign -y ghcr.io/example/base@{digest}\n', log)
            self.assertIn(f'ghcr.io/example/base@{digest} base.spdx.json', log)
            self.assertIn(f'attest {digest}\n', log)
            self.assertLess(log.index(f'attest {digest}\n'), log.index('oras tag '))
        self.assertEqual(log.count('cosign sign -y ghcr.io/example/base@sha256:test-sbom'), 2)
        self.assertIn(f"oras tag ghcr.io/example/base@{outputs['second_digest']} 26.08.4", log)
        self.assertTrue(self.point.exists())
        # The digest is over the exact dry-run output sent to oras.
        docker = next(line for line in log.splitlines() if line.startswith('docker ') and ':26.08.4 ' in line)
        self.assertEqual(outputs['second_digest'], 'sha256:' + hashlib.sha256((docker[7:] + '\n').encode()).hexdigest())

    def test_interruption_never_publishes_point_and_retry_finishes(self):
        for failure in ('image-sign', 'attach', 'sbom-sign', 'image-sign-2',
                        'attach-2', 'sbom-sign-2', 'attest-1', 'attest-2'):
            with self.subTest(failure=failure):
                self.point.unlink(missing_ok=True)
                self.log.write_text('')
                success, _ = self.publish(failure)
                self.assertFalse(success)
                self.assertFalse(self.point.exists())
                self.assertNotIn('oras tag ', self.log.read_text())
                success, _ = self.publish()
                self.assertTrue(success)
                self.assertTrue(self.point.exists())

    def test_retry_uses_current_staging_children_and_labels_for_point_index(self):
        success, _ = self.publish('attest-2')
        self.assertFalse(success)
        self.log.write_text('')
        success, outputs = self.publish()
        self.assertTrue(success)
        self.assertEqual(outputs['second_tag'], '26.08.4')
        log = self.log.read_text()
        for arch in ('x86_64', 'aarch64'):
            self.assertEqual(log.count(f'--no-tags --creds test:test docker://ghcr.io/example/base:staging-{arch}\n'), 1)
            self.assertNotIn(f'docker://ghcr.io/example/base-{arch}:26.08.4', log)
            self.assertIn(f'ghcr.io/example/base@sha256:staging-{arch}', log)
        indexes = [line for line in log.splitlines() if line.startswith('docker ')]
        self.assertEqual(len(indexes), 2)
        for index in indexes:
            self.assertIn('index:org.opencontainers.image.revision=current', index)
            self.assertNotIn('index:org.opencontainers.image.revision=old', index)

    def test_existing_immutable_point_is_not_republished(self):
        self.point.touch()
        success, outputs = self.publish()
        self.assertTrue(success)
        self.assertEqual(outputs['tag'], '26.08')
        self.assertNotIn('second_digest', outputs)
        self.assertNotIn('oras tag ghcr.io/example/base@' + outputs['digest'] + ' 26.08.4', self.log.read_text())
        self.assertNotIn('index:org.opencontainers.image.ref.name=ghcr.io/example/base:26.08.4', self.log.read_text())


if __name__ == '__main__':
    unittest.main()
