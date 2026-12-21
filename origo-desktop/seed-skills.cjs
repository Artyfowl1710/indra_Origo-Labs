const fs = require('node:fs');
const path = require('node:path');

function seedBundledSkills(sourceRoot, profileRoot) {
  if (!fs.existsSync(sourceRoot)) return [];

  const profile = fs.lstatSync(profileRoot);
  if (!profile.isDirectory() || profile.isSymbolicLink()) {
    throw new Error('Indra profile must be a real directory before bundled skills are copied.');
  }

  const destinationRoot = path.join(profileRoot, 'skills');
  fs.mkdirSync(destinationRoot, { recursive: true });
  const destinationStats = fs.lstatSync(destinationRoot);
  if (!destinationStats.isDirectory() || destinationStats.isSymbolicLink()) {
    throw new Error('Indra profile skills path must be a real directory.');
  }

  const copied = [];
  for (const entry of fs.readdirSync(sourceRoot, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;

    const source = path.join(sourceRoot, entry.name);
    const manifest = path.join(source, 'SKILL.md');
    if (!fs.existsSync(manifest) || !fs.lstatSync(manifest).isFile()) continue;

    const destination = path.join(destinationRoot, entry.name);
    if (fs.existsSync(destination)) continue;
    fs.cpSync(source, destination, { recursive: true, errorOnExist: true, force: false });
    copied.push(entry.name);
  }
  return copied;
}

module.exports = { seedBundledSkills };
