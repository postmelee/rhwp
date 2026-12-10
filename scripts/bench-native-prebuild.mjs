// Fork experiment. Resolve logical cases against this checkout's generated suite mapping.
import { spawnSync } from 'node:child_process';
import { buildCaseIndex, deriveManifest } from './rust-test-suite-manifest.mjs';

const [, , ...cases] = process.argv;
if (!cases.length) throw new Error('No Native cases supplied');
const index = buildCaseIndex(deriveManifest());
const targets = new Set(cases.map(name => {
  const target = index.get(name);
  if (!target) throw new Error(`Unknown Native case: ${name}`);
  return target;
}));
const args = ['test', '--locked', '--profile', 'release-test', '--features', 'native-skia', '--no-run', '--lib'];
for (const target of targets) args.push('--test', target);
const result = spawnSync('cargo', args, { stdio: 'inherit' });
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
