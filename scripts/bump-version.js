import { readFileSync, writeFileSync } from "node:fs";

const { version } = JSON.parse(readFileSync("package.json", "utf8"));
const check = process.argv.includes("--check");
const targets = [
  ["src-tauri/Cargo.toml", "open-autoediting"],
  ["src-tauri/Cargo.lock", "open-autoediting"],
  ["engine/pyproject.toml", "video-engine"],
  ["engine/uv.lock", "video-engine"],
];

for (const [file, name] of targets) {
  const source = readFileSync(file, "utf8");
  const pattern = new RegExp(`^name = "${name}"\\r?\\nversion = "([^"]+)"`, "m");
  const match = pattern.exec(source);
  if (!match) throw new Error(`Missing version for ${name} in ${file}`);
  if (match[1] === version) continue;
  if (check) throw new Error(`${file} has ${match[1]}, expected ${version}`);
  writeFileSync(file, source.replace(pattern, match[0].replace(match[1], version)));
}
