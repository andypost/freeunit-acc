#!/bin/sh
# Named access keys for /control/ in the running FreeUnit.
#
#   control-key list                names, each with its end or "no end"
#   control-key add NAME [TIME]     new name; prints its key
#   control-key renew NAME [TIME]   new key for a name; the old key stops working
#   control-key remove NAME         the key of this name stops working
#   control-key adopt NAME          give a name to a key that has none
#   control-key prune               remove the keys that are past their end
#
# TIME is how long the key lives: 90m, 12h or 30d.  Without it the key has no
# end.  FreeUnit cannot compare times, so "prune" must run from cron: a key
# lives until the first run after its end.
#
# A key is printed once, alone on standard output.  CONTROL_SOCK is the control
# socket.  Run it as a user who may use that socket.  Needs curl, jq, openssl.
#
# There is no other list of names: each name is one route, with the name in its
# X-Control-User response header and the end in X-Control-Until.  One key without
# an end always stays: it is the pattern for the next name.  "add" leaves out the
# files that only the owner may read, see $owner_only.
set -eu

sock=${CONTROL_SOCK:-/run/control.unit.sock}
url=http://localhost/config/routes

# A new name does not get these addresses.
owner_only='["/control/work.json"]'

die() { echo "control-key: $1" >&2; exit 1; }
api() { curl -sS --fail-with-body --unix-socket "$sock" "$@"; }

# The filters below see only the routes that have a key.
defs='def keyed: (.match | type == "object") and (.match.cookies | type == "object")
                 and (.match.cookies | has("control_key"));
      def user: .action.response_headers["X-Control-User"];
      def until: .action.response_headers["X-Control-Until"];
      def names: [.[] | select(keyed) | user];
      def set_until: if $until == "" then del(.action.response_headers["X-Control-Until"])
                     else .action.response_headers["X-Control-Until"] = $until end;
      def expired: keyed and until != null and until <= (now | todate);'

cmd=${1:-}
name=${2:-}
time=${3:-}

case $cmd in
list | prune) ;;
add | renew | remove | adopt)
    printf '%s\n' "$name" | grep -Eqx '[a-z][a-z0-9-]{0,31}' ||
        die "a name has 1 to 32 characters: a-z, 0-9 and -, and starts with a letter"
    ;;
*) die "use: list | add NAME [TIME] | renew NAME [TIME] | remove NAME | adopt NAME | prune" ;;
esac

seconds=0
if [ -n "$time" ]; then
    case $cmd in add | renew) ;; *) die "$cmd takes no time" ;; esac
    printf '%s\n' "$time" | grep -Eqx '[1-9][0-9]{0,3}[mhd]' || die "a time is 90m, 12h or 30d"
    case $time in
    *m) seconds=$((${time%m} * 60)) ;;
    *h) seconds=$((${time%h} * 3600)) ;;
    *d) seconds=$((${time%d} * 86400)) ;;
    esac
fi

old=$(api "$url") || die "cannot read the routes"

if [ "$cmd" = list ]; then
    printf '%s' "$old" | jq -r --arg until "" \
        "$defs"' .[] | select(keyed) | (user // "(no name)") + "  " + (until // "no end")'
    exit
fi

known=$(printf '%s' "$old" | jq --arg n "$name" --arg until "" "$defs"' names | index([$n]) != null')
key=

case $cmd in
add)
    [ "$known" = false ] || die "$name has a key already, use renew"
    edit='(map(keyed) | index([true])) as $i
          | if $i == null then error("no route with a key to copy") else . end
          | .[:$i] + [.[$i] | .match.cookies.control_key = $key
                            | .match.uri -= $owner_only
                            | .action.response_headers["X-Control-User"] = $n
                            | set_until] + .[$i:]'
    ;;
renew)
    [ "$known" = true ] || die "no key for $name"
    edit='map(if keyed and user == $n then .match.cookies.control_key = $key | set_until else . end)'
    ;;
remove)
    [ "$known" = true ] || die "no key for $name"
    edit='map(select((keyed and user == $n) | not))'
    ;;
prune) edit='map(select(expired | not))' ;;
adopt)
    [ "$known" = false ] || die "$name has a key already"
    edit='if (names | map(select(. == null)) | length) != 1 then error("not exactly one key without a name") else . end
          | map(if keyed and user == null
                then .action.response_headers["X-Control-User"] = $n else . end)'
    ;;
esac

case $cmd in add | renew) key=$(openssl rand -hex 32) ;; esac

until=
[ "$seconds" = 0 ] || until=$(jq -rn "now + $seconds | todate")

# The key goes through the environment and standard input, so it is not in the
# list of processes.
new=$(printf '%s' "$old" | key=$key jq --arg n "$name" --arg until "$until" \
    --argjson owner_only "$owner_only" \
    "$defs"' env.key as $key | . as $old | '"$edit"'
             | if . == $old then empty
               elif any(.[]; keyed and until == null) then .
               else error("one key without an end must stay") end') ||
    die "nothing was changed"

# Only "prune" can find nothing to do.
[ -n "$new" ] || exit 0

# The list is written as a whole, so do not undo what somebody else changed in
# the meantime.
[ "$(api "$url")" = "$old" ] || die "the routes changed meanwhile, nothing was changed, run it again"

printf '%s' "$new" | api -X PUT --data-binary @- "$url" >/dev/null ||
    die "FreeUnit refused the routes, nothing was changed"

[ -z "$key" ] || printf '%s\n' "$key"
echo "$cmd${name:+ $name}: done${until:+, until $until}" >&2
