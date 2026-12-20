#!/bin/sh
# Superuser access is local only; application roles authenticate over the network.
cat > "$PGDATA/pg_hba.conf" <<'HBA'
local   all   postgres                 trust
local   all   all                      scram-sha-256
host    all   postgres   all           reject
host    all   all        all           scram-sha-256
HBA
