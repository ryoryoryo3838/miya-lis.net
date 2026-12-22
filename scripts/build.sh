#!/bin/sh
# Build the site.
#
#   build.sh project VAULT  project the vault's public trees into
#                           .projection/public-forest.json
#   build.sh favs           fetch the songs last added to the YouTube playlist in
#                           favs.json (needs YOUTUBE_API_KEY), after project
#   build.sh convert        convert that projection into trees/*.tree
#   build.sh forest         build the forest and dress it in the site's shell
#
# project needs only Node, so CI can compare the projection with the last
# deployed one before it installs anything else.
#
# The vault is private. What leaves it is settled by the Forester hybrid
# plugin's public projection (PROJECTOR names its dist/project-public.mjs):
# the notes in projection.json's scope that the file and heading markers make
# public, plus bibliographic records of the literature they cite. The
# projection is fail-closed and prints only a status and diagnostic codes,
# never note text or paths, because this repository's CI logs are public.
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# The forest is the repository root, laid out as `forester init` makes one.
cd "$script_dir/.."

# A note is public only if it says so (publish: true in its front matter);
# projection.json names no public folder, so an unmarked note stays private
# wherever it lies. Only the folders in its scope are projected at all, and
# publish: false, or a #private heading, withholds what it marks. Nothing outside
# the scope is ever published, except bibliographic records of literature that a
# public tree cites.
project_vault() {
  vault=$1
  projector=${PROJECTOR:?build.sh: set PROJECTOR to dist/project-public.mjs of the Forester plugin}
  rm -rf .projection
  mkdir .projection
  set -- $(python3 -c 'import json; print(" ".join("--scope " + f for f in json.load(open("projection.json"))["scope"]))')
  # The images the public trees place (a book note's cover) are written,
  # sanitized and named by their digest, to .projection/media.
  node "$projector" --vault "$vault" --out "$PWD/.projection/public-forest.json" \
    --media-dir "$PWD/.projection/media" --config projection.json --format forest "$@"
  # An empty projection is a valid one, but it is never the site: without this,
  # a vault whose notes lost their marks would replace every page with nothing.
  python3 -c 'import json, sys; sys.exit(0 if any(t["id"] == "index" for t in json.load(open(".projection/public-forest.json"))["trees"]) else "build.sh: the projection has no home page; nothing is published")'
  # The subject hierarchy as SKOS, if it names nothing the projection does not.
  python3 scripts/subjects.py "$vault/subjects.ttl" .projection/public-forest.json .projection/subjects.ttl
}

# The songs shown above the record shelf. .favs keeps the albums found and the
# last answer between runs; a service that does not answer stops nothing.
fetch_favs() {
  python3 scripts/favs.py favs.json .favs .projection/favs.json .projection/media
}

# tree_of_md's public mode validates the projection again and refuses what it
# does not know. TREE_OF_MD names the executable; failing that, the one on PATH.
convert_projection() {
  tree_of_md=${TREE_OF_MD:-$(command -v tree_of_md || true)}
  if [ -z "$tree_of_md" ]; then
    echo "build.sh: no tree_of_md executable found; set TREE_OF_MD" >&2
    exit 1
  fi
  rm -rf trees
  "$tree_of_md" --public-forest .projection/public-forest.json --out-dir trees
}

# Forester is installed with opam (`opam install forester.6.0`), so it is on
# PATH; FORESTER names a different one.
build_forest() {
  forester=${FORESTER:-$(command -v forester || true)}
  if [ -z "$forester" ] || [ ! -x "$forester" ]; then
    echo "build.sh: no forester executable found; opam install forester.6.0, or set FORESTER" >&2
    exit 1
  fi

  # Forester only adds to output/, so a tree that was renamed or unpublished
  # would otherwise stay on the site.
  rm -rf output
  "$forester" build forest.toml
  # tree_of_md points an image node at /media/<sha256>.jpg.
  if [ -d .projection/media ]; then
    mkdir -p output/media
    cp .projection/media/*.jpg output/media/
  fi
  if [ -f .projection/subjects.ttl ]; then
    cp .projection/subjects.ttl output/
  fi
  # The theme is the forester-theme submodule (miya-lis-forester-theme).
  python3 forester-theme/scripts/decorate.py
}

case "${1:-}" in
  project) project_vault "${2:?usage: build.sh project VAULT}" ;;
  favs) fetch_favs ;;
  convert) convert_projection ;;
  forest) build_forest ;;
  *)
    echo "usage: build.sh project VAULT | build.sh favs | build.sh convert | build.sh forest" >&2
    exit 2
    ;;
esac
