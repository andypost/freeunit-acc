#!/bin/sh
# Invitations for people at /friends/, on fu-ops.  Run as root:
#   sh install.sh        checks, one more application in the FreeUnit of fu-control-bot, one route of the site
#   sh install.sh undo   takes the route, the application and its files away; the database stays
# The desk of the bots, its files and its restart are not touched.
# It never prints the configuration of the site, because the keys stand in it.
set -eu
umask 077

site_sock=${SITE_SOCK:-/run/control.unit.sock}
own_sock=${OWN_SOCK:-/var/lib/control-bot/unit/control.sock}
site=${SITE:-freeunit.andypost.dev}
app=${APP:-/srv/fu-control-bot/friends}
data=${DATA:-/var/lib/control-bot}
command=${COMMAND:-/usr/local/sbin/town-friends}
copies=${COPIES:-/home/alpine}
address=127.0.0.1:8215
here=$(cd "$(dirname "$0")" && pwd)

die() { echo "install: $1" >&2; exit 1; }
api() { s=$1; shift; curl -sS --fail-with-body --unix-socket "$s" "$@"; }
code() { curl -s -m 10 -o /dev/null -w '%{http_code}' "$1" || true; }
has() { [ "$(printf '%s' "$routes" | jq "any(.[]; $1)")" = true ]; }
ours=".action.proxy? == \"http://$address\""
is405='.match.uri? == "/control/*" and .action.return? == 405'

put_routes() { # stdin: the new routes, made from $routes
    new=$(cat)
    [ -n "$new" ] || die "no new routes"
    [ "$(api "$site_sock" http://localhost/config/routes)" = "$routes" ] || die "the routes changed meanwhile, run it again"
    printf '%s' "$new" | api "$site_sock" -X PUT --data-binary @- http://localhost/config/routes >/dev/null
}
undo() {
    routes=$(api "$site_sock" http://localhost/config/routes)
    if has "$ours"; then
        printf '%s' "$routes" | jq "map(select($ours | not))" | put_routes
    fi
    api "$own_sock" -X DELETE "http://localhost/config/listeners/$address" >/dev/null 2>&1 || true
    api "$own_sock" -X DELETE http://localhost/config/applications/friends >/dev/null 2>&1 || true
    rm -rf "$app"
    rm -f "$command"
}

[ "$(id -u)" = 0 ] || die "run it as root"
if [ "${1:-}" = undo ]; then
    undo
    [ "$(code "http://$address/friends/")" = 000 ] || die "something still answers on $address"
    echo "undone; the database stays in $data/friends.db"
    exit
fi

# Checks first, before anything is written.
routes=$(api "$site_sock" http://localhost/config/routes)
has "$is405" || die "no route with 405 for /control/*, nothing was changed"
has "$ours" && die "it is installed already"
[ ! -e "$app" ] || die "$app exists, run undo first"
[ "$(code "http://$address/")" = 000 ] || die "something listens on $address"
api "$own_sock" http://localhost/config/applications/control-bot >/dev/null || die "the service fu-control-bot does not answer"
[ -e "$data/auth.db" ] || die "no $data/auth.db: install the desk with the split database first"
python3 -I -c 'import sqlite3' || die "python3 has no sqlite3"
free=$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)
[ "$free" -ge 200 ] || die "only $free MB of memory available, 200 wanted"

copy=$copies/friends-$(date -u +%Y%m%dT%H%M%SZ)
mkdir "$copy"
printf '%s' "$routes" > "$copy/routes-before.json"

fail() { undo; die "$1; everything was taken back"; }
mkdir -p "$app"
cp "$here/friends.py" "$here/friends.js" "$here/friends.css" "$here/qrcode.js" "$here/../desk/bots.py" "$app/"
chmod 755 "$app" "$app/friends.py"
chmod 644 "$app/friends.js" "$app/friends.css" "$app/qrcode.js" "$app/bots.py"
ln -sf "$app/friends.py" "$command"

jq -n --arg path "$app" --arg db "$data/friends.db" --arg bots "$data/bots.db" --arg site "https://$site" '{type: "python", path: $path, module: "friends",
    environment: {FRIENDS_DB: $db, FRIENDS_SITE: $site, CONTROL_BOT_DB: $bots},
    processes: {max: 1, spare: 0, idle_timeout: 20}, limits: {timeout: 10}}' |
    api "$own_sock" -X PUT --data-binary @- http://localhost/config/applications/friends >/dev/null || fail "the application was refused"
printf '{"pass": "applications/friends"}' |
    api "$own_sock" -X PUT --data-binary @- "http://localhost/config/listeners/$address" >/dev/null || fail "the listener was refused"
"$command" list >/dev/null || fail "the command does not work"
[ "$(code "http://$address/friends/")" = 200 ] && [ "$(code "http://$address/friends/friends.js")" = 200 ] &&
    [ "$(curl -s -m 10 "http://$address/friends/state")" = '{"state": "out"}' ] || fail "the page does not answer"

# The site last: before the route that refuses other methods in /control/, so also before the shared folder.
printf '%s' "$routes" | jq --arg site "$site" --arg to "http://$address" "
    (map($is405) | index(true)) as \$i
    | .[:\$i] + [{match: {host: \$site, uri: [\"/friends\", \"/friends/*\"]}, action: {proxy: \$to}}] + .[\$i:]" | put_routes

echo "installed; the old routes are in $copy; to undo: sh $here/install.sh undo"
echo "the switch without the page: town-friends off"
