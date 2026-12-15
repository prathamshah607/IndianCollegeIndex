const { join } = require("node:path");
const { DatabaseSync } = require("node:sqlite");

const release = join(__dirname, "..", "site", "dist-d1");

function openRelease(directory = release) {
  return new DatabaseSync(join(directory, "site.sqlite"), { readOnly: true });
}

function readBody(db, path) {
  const parts = db.prepare("SELECT body FROM resource_parts WHERE path = ? ORDER BY part").all(path);
  if (!parts.length) throw new Error(`Missing D1 resource ${path}`);
  return Buffer.concat(parts.map(({ body }) => Buffer.from(body, "base64")));
}

module.exports = { openRelease, readBody };
