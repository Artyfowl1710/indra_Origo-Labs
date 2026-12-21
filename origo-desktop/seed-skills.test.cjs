const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { seedBundledSkills } = require('./seed-skills.cjs');

test('bundled skills seed once and preserve existing profile skills', () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'indra-seed-skills-'));
  const bundled = path.join(temp, 'bundled');
  const profile = path.join(temp, 'profile');
  const installed = path.join(profile, 'skills');
  fs.mkdirSync(path.join(bundled, 'new-skill'), { recursive: true });
  fs.mkdirSync(path.join(bundled, 'existing-skill'), { recursive: true });
  fs.mkdirSync(path.join(bundled, 'not-a-skill'), { recursive: true });
  fs.mkdirSync(path.join(installed, 'existing-skill'), { recursive: true });
  fs.writeFileSync(path.join(bundled, 'new-skill', 'SKILL.md'), 'new bundled skill');
  fs.writeFileSync(path.join(bundled, 'new-skill', 'helper.py'), 'print("ready")');
  fs.writeFileSync(path.join(bundled, 'existing-skill', 'SKILL.md'), 'bundled version');
  fs.writeFileSync(path.join(installed, 'existing-skill', 'SKILL.md'), 'user version');
  fs.writeFileSync(path.join(bundled, 'not-a-skill', 'README.md'), 'not installable');

  try {
    assert.deepEqual(seedBundledSkills(bundled, profile), ['new-skill']);
    assert.equal(fs.readFileSync(path.join(installed, 'new-skill', 'helper.py'), 'utf8'), 'print("ready")');
    assert.equal(fs.readFileSync(path.join(installed, 'existing-skill', 'SKILL.md'), 'utf8'), 'user version');
    assert.deepEqual(seedBundledSkills(bundled, profile), []);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
});
