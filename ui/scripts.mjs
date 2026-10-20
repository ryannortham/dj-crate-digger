import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
const files = [
  "src/app.js",
  "src/layout.js",
  "src/core.js",
  "src/outcomes.js",
  "src/media.js",
  "src/playback.js",
  "src/crates.js",
  "src/people.js",
  "src/dig.js",
  "src/dig-history.js",
  "src/tuning.js",
  "src/activity.js",
  "src/style.css",
  "src/index.html",
];
const mode = process.argv[2];
for (const file of files) {
  const source = await readFile(new URL(file, import.meta.url), "utf8");
  const formatted = source.replace(/[\t ]+$/gm, "").trimEnd() + "\n";
  if (mode === "format")
    await writeFile(new URL(file, import.meta.url), formatted);
  if (mode === "lint") {
    if (formatted !== source) throw new Error(`${file}: trailing whitespace`);
    if (file.endsWith(".js")) {
      const result = spawnSync(process.execPath, ["--check", file], {
        stdio: "inherit",
      });
      if (result.status) process.exit(result.status);
    }
  }
}
if (mode === "build") {
  const root = new URL(
    "../crate_digger/interfaces/api/static/",
    import.meta.url,
  );
  await mkdir(new URL("assets/", root), { recursive: true });
  for (const file of files)
    await cp(
      new URL(file, import.meta.url),
      new URL(
        file.endsWith("index.html")
          ? "index.html"
          : `assets/${file.split("/").pop()}`,
        root,
      ),
    );
}
