#!/bin/sh
# Deletes a site that the page built. Usage: delete-site.sh NAME FOLDER LOGIN_FILE
# "ddev delete" removes the containers, volumes, network and images of the site.
# It keeps the folder with the files, so this script removes that too.
set -eu
name=$1 folder=$2 login=$3
case $folder in
    /*/"$name") ;;
    *) echo "Refused: $folder is not a folder of $name" >&2; exit 2 ;;
esac
if ddev describe "$name" >/dev/null 2>&1; then
    # -O: no snapshot of the database. The page asked for the name to confirm.
    ddev delete -Oy "$name"
fi
if ! rm -rf "$folder"; then
    echo "Some files belong to another user, for example to root from a container."
    echo "DDEV and Docker are clean. To remove the files, run this yourself:"
    echo "    sudo rm -rf '$folder'"
    exit 1
fi
rm -f "$login"
echo "Deleted $name."
