'use strict';
// Build step (run in the image build only): fingerprints static files and writes
// public/manifest.json with a header comment rendered from a template string.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const pkg = require('../package.json');

const PUBLIC = path.join(__dirname, '..', 'public');
const BANNER = '/* ${name} ${version} built ${date} */';

function compile(template) {
  // eslint-disable-next-line no-new-func
  return new Function('ctx', `with (ctx) { return \`${template}\`; }`);
}

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const full = path.join(dir, e.name);
    return e.isDirectory() ? walk(full) : [full];
  });
}

const banner = compile(BANNER)({ name: pkg.name, version: pkg.version, date: new Date().toISOString().slice(0, 10) });
const files = {};
for (const file of walk(PUBLIC)) {
  const rel = path.relative(PUBLIC, file).split(path.sep).join('/');
  if (rel === 'manifest.json') continue;
  files[rel] = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex').slice(0, 12);
}
fs.writeFileSync(path.join(PUBLIC, 'manifest.json'), `${JSON.stringify({ banner, files }, null, 2)}\n`);
console.log(`${Object.keys(files).length} assets fingerprinted`);
