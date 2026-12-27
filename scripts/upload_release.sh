#!/usr/bin/env bash
set -euo pipefail
version=$(node -p "require('./package.json').version")
product=$(node -p "require('./src-tauri/tauri.win-x64.conf.json').productName")
tag="v$version"
commit=$(git rev-parse HEAD)
if git show-ref --verify --quiet "refs/tags/$tag" && [[ $(git rev-parse "refs/tags/$tag^{commit}") != "$commit" ]]; then
  echo "$tag already points to another commit" >&2
  exit 1
fi

cd release
# GitHub strips non-ASCII characters from uploaded filenames.
windows="open-autoediting_${version}_x64-setup.exe"
cp "${product}_${version}_x64-setup.exe" "$windows"
assets=()
for file in "$windows" "open-autoediting_${version}_aarch64.dmg"; do
  test -s "$file" || { echo "Missing installer: $file" >&2; exit 1; }
  sha256sum "$file" > "$file.sha256"
  assets+=("$file" "$file.sha256")
done

if draft=$(gh release view "$tag" --json isDraft --jq .isDraft); then
  if [[ "$draft" != true ]]; then
    echo "Refusing to replace published release $tag" >&2
    exit 1
  fi
  gh release edit "$tag" --target "$commit"
else
  gh release create "$tag" --draft --target "$commit" --title "open-autoediting $version"
fi
gh release upload "$tag" "${assets[@]}" --clobber
