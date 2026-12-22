#!/bin/bash
echo x > log.txt
echo y >> "$name"
echo z 2>&1 >/dev/null
rm -rf build/cache
mv a.txt b.txt
mkdir -p out
cat <<<x | tee report.txt
export SPRAWL_HOME=/x
unset SPRAWL_X
sqlite3 db.sqlite "INSERT INTO findings VALUES (1)"
sqlite3 db.sqlite "SELECT 1"
