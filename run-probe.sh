#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

set -euo pipefail

base=83ab64f70e1aa3cd00087abd23f0777d1fde8636
head=fb6e88967a08111fcc73e68503cd6f05d4568ed1
upstream=https://github.com/unslothai/unsloth.git
root=$(pwd)
scratch="$root/temp/repro"
mkdir -p "$scratch"
git init --bare --quiet "$scratch/refs.git"
git --git-dir="$scratch/refs.git" fetch --no-tags --depth=1 "$upstream" "$base" "$head"

for side in before head candidate; do
  revision=$head
  if [[ "$side" == before ]]; then
    revision=$base
  fi
  checkout="$scratch/$side"
  mkdir "$checkout"
  git --git-dir="$scratch/refs.git" archive "$revision" studio/frontend | tar -x -C "$checkout"
done

(
  cd "$scratch/candidate"
  export GIT_CEILING_DIRECTORIES="$scratch"
  git apply --check --whitespace=error-all "$root/candidate.patch"
  git apply --whitespace=error-all "$root/candidate.patch"
)
candidate_hash=$(sha256sum candidate.patch | cut -d ' ' -f 1)
frontend="$scratch/head/studio/frontend"
cmp "$scratch/before/studio/frontend/package-lock.json" "$frontend/package-lock.json"
(
  cd "$frontend"
  npm ci --ignore-scripts --no-fund --no-audit
)
for side in before head candidate; do
  side_frontend="$scratch/$side/studio/frontend"
  if [[ "$side" != head ]]; then
    ln -s "$frontend/node_modules" "$side_frontend/node_modules"
  fi
  revision=$head
  case "$side" in
    before) revision=$base ;;
    candidate) revision="$head+patch-sha256:$candidate_hash" ;;
  esac
  (
    cd "$side_frontend"
    if ! ./node_modules/.bin/vite build >"$scratch/build-$side.log" 2>&1; then
      tail -n 60 "$scratch/build-$side.log"
      exit 1
    fi
  )
  "$root/temp/browser-env/bin/python" "$root/probe.py" --frontend "$side_frontend/dist" --side "$side" --revision "$revision"
done
