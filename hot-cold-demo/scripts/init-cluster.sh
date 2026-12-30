#!/usr/bin/env bash
set -euo pipefail

init_rs() {
  local host="$1" port="$2" name="$3" configsvr="$4"
  local cfg="{_id:'${name}',members:[{_id:0,host:'${host}:${port}'}]"
  if [[ "$configsvr" == yes ]]; then cfg+=",configsvr:true"; fi
  cfg+="}"
  local reachable=0
  for attempt in {1..90}; do
    if mongosh --quiet --host "$host" --port "$port" --eval 'quit(db.runCommand({ping:1}).ok?0:1)' >/dev/null 2>&1; then
      reachable=1
      break
    fi
    sleep 1
  done
  if [[ "$reachable" != 1 ]]; then
    echo "ERROR: ${name} did not accept connections within 90 seconds" >&2
    exit 1
  fi
  if ! mongosh --quiet --host "$host" --port "$port" --eval 'quit(rs.status().ok?0:1)' >/dev/null 2>&1; then
    mongosh --quiet --host "$host" --port "$port" --eval "rs.initiate(${cfg})"
  fi
  for attempt in {1..90}; do
    if mongosh --quiet --host "$host" --port "$port" --eval 'quit(db.hello().isWritablePrimary?0:1)' >/dev/null 2>&1; then
      echo "${name} is PRIMARY"
      return
    fi
    sleep 1
  done
  echo "ERROR: ${name} did not become PRIMARY within 90 seconds" >&2
  mongosh --quiet --host "$host" --port "$port" --eval 'rs.status()' || true
  exit 1
}

init_rs cfg 27019 rsConfig yes
init_rs hot1 27018 rsHot no
init_rs cold1 27018 rsCold no
