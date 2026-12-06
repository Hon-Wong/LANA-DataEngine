#!/bin/bash
# User-space toolchains for the L3 execution filter (Claude 2026-11-02): official release tarballs, sha256-checked,
# unpacked into our own scratch directory (no root, nothing system-wide). Login node (needs the network).
set -eu
T=/leonardo_scratch/large/userexternal/hwang004/claude_toolchains_20261102
mkdir -p $T/dl; cd $T/dl
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $T/install.log; }
# Node.js 20 LTS
NV=v20.18.0; NF=node-$NV-linux-x64.tar.xz
[ -f $NF ] || curl -sSfL --max-time 600 -o $NF https://nodejs.org/dist/$NV/$NF
curl -sSfL --max-time 60 https://nodejs.org/dist/$NV/SHASUMS256.txt | grep " $NF\$" | sha256sum -c - && log "node sha256 ok"
[ -d $T/node ] || { mkdir -p $T/node && tar -xJf $NF -C $T/node --strip-components=1; }
log "node $($T/node/bin/node --version)"
# Go
GV=go1.23.2; GF=$GV.linux-amd64.tar.gz
[ -f $GF ] || curl -sSfL --max-time 600 -o $GF https://go.dev/dl/$GF
GS=$(curl -sSfL --max-time 60 "https://go.dev/dl/?mode=json&include=all" | python3 -c "import json,sys; d=json.load(sys.stdin); print([f['sha256'] for r in d for f in r['files'] if f['filename']=='$GF'][0])")
echo "$GS  $GF" | sha256sum -c - && log "go sha256 ok"
[ -d $T/go ] || { mkdir -p $T/go && tar -xzf $GF -C $T/go --strip-components=1; }
log "go $($T/go/bin/go version)"
# Rust (standalone installer)
RV=1.82.0; RF=rust-$RV-x86_64-unknown-linux-gnu.tar.xz
[ -f $RF ] || curl -sSfL --max-time 1200 -o $RF https://static.rust-lang.org/dist/$RF
curl -sSfL --max-time 60 https://static.rust-lang.org/dist/$RF.sha256 | awk '{print $1"  '$RF'"}' | sha256sum -c - && log "rust sha256 ok"
if [ ! -x $T/rust/bin/rustc ]; then
  rm -rf rustsrc && mkdir rustsrc && tar -xJf $RF -C rustsrc --strip-components=1
  rustsrc/install.sh --prefix=$T/rust --components=rustc,rust-std-x86_64-unknown-linux-gnu --disable-ldconfig > $T/rust_install.log 2>&1
  rm -rf rustsrc
fi
log "rust $($T/rust/bin/rustc --version)"
log done
