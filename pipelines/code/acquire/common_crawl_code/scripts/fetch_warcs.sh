#!/bin/bash
# fetch_warcs.sh CRAWL N: download N evenly spaced WARC files of a Common Crawl snapshot (web_code pilot, code-data
# session f92a5d38, 2026-11-27). Login node (internet); 6 parallel curl, retries; resumable (complete files skipped,
# partial .part files resumed with -C -). Output: $W/warc/<CRAWL>/<basename>.
set -u
W=/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127
CRAWL=${1:?CRAWL}; N=${2:-100}
D=$W/warc/$CRAWL; mkdir -p $D
cd $D
[ -s warc.paths.gz ] || curl -sf --retry 5 -o warc.paths.gz https://data.commoncrawl.org/crawl-data/$CRAWL/warc.paths.gz || exit 1
zcat warc.paths.gz | awk -v n=$N 'NR==FNR{c++; next} {i++} (i-1) % int(c/n) == 0 && k < n {print; k++}' <(zcat warc.paths.gz) - > sample.txt
echo "$(date -u +%FT%TZ) start crawl=$CRAWL n=$(wc -l < sample.txt) of $(zcat warc.paths.gz | wc -l)" >> $W/logs/fetch_warcs.log
get() { p=$1; b=$(basename $p); [ -s $b ] && return 0
  curl -sf --retry 8 --retry-delay 20 -C - -o $b.part https://data.commoncrawl.org/$p && mv $b.part $b && echo "$(date -u +%FT%TZ) ok $b $(stat -c %s $b)" >> $W/logs/fetch_warcs.log || echo "$(date -u +%FT%TZ) FAIL $b" >> $W/logs/fetch_warcs.log; }
export -f get; export W
xargs -P 6 -I{} bash -c 'get {}' < sample.txt
echo "$(date -u +%FT%TZ) done crawl=$CRAWL files=$(ls $D/*.warc.gz 2>/dev/null | wc -l)" >> $W/logs/fetch_warcs.log
