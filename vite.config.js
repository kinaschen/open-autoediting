import { readFileSync } from "node:fs";
import { defineConfig } from "vite";

// Match the Python 3.12 release environment without shipping lockfiles in the UI.
function lockedVersion(path, name) {
  const entries = readFileSync(path, "utf8").split("[[package]]");
  const entry = entries.find(section => section.match(/^name = "([^"]+)"/m)?.[1] === name &&
    (!section.includes("resolution-markers") || section.includes("python_full_version >= '3.12'")));
  const version = entry?.match(/^version = "([^"]+)"/m)?.[1];
  if (!version) throw new Error("Missing locked version for " + name);
  return version;
}

export default defineConfig({
  define: {
    __CREDIT_VERSIONS__: JSON.stringify({
      scene: lockedVersion("engine/uv.lock", "scenedetect"),
      cv: lockedVersion("engine/uv.lock", "opencv-python"),
      numpy: lockedVersion("engine/uv.lock", "numpy"),
      tauri: lockedVersion("src-tauri/Cargo.lock", "tauri"),
    }),
  },
});
