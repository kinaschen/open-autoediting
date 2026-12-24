import js from "@eslint/js";
import ts from "typescript-eslint";
import { defineConfig } from "eslint/config";

export default defineConfig({
  files: ["src/**/*.ts"],
  extends: [js.configs.recommended, ts.configs.recommended],
});
