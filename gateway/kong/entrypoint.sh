#!/bin/sh
# Renders the declarative config with JWT_SECRET from the environment, then
# starts Kong. The substitution is literal (no regex), so any characters in
# the secret are safe.
set -eu
: "${JWT_SECRET:?JWT_SECRET must be set}"
awk 'BEGIN { s = ENVIRON["JWT_SECRET"]; p = "${JWT_SECRET}" }
     { while ((i = index($0, p)) > 0) { $0 = substr($0, 1, i - 1) s substr($0, i + length(p)) } print }' \
    /kong/kong.template.yml > /tmp/kong.yml
exec /docker-entrypoint.sh kong docker-start
