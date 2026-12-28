#!/bin/sh
# Builds a new DDEV project. Usage: new-site.sh KIND FOLDER LOGIN_FILE
# The page calls this. KIND is drupal or wordpress. FOLDER must not exist yet.
set -eu
kind=$1 folder=$2 login=$3
mkdir -p "$(dirname "$folder")"
mkdir "$folder"
cd "$folder"
name=$(basename "$folder")

# The installers print a random admin password. The page shows what this script
# prints, so their output goes only to a file that nobody else can read.
keep_login() {
    rm -f "$login"
    (umask 077; : > "$login")
    "$@" > "$login" 2>&1 || {
        echo "The installer failed. Its output is in $login"
        echo "The file can hold the admin password, so this page does not show it."
        exit 1
    }
}

case $kind in
drupal)
    # The Drupal version must match the project type, which sets the PHP version.
    ddev config --project-type=drupal11 --docroot=web --project-name="$name"
    ddev start -y
    ddev composer create-project "drupal/recommended-project:^11"
    # Drush 15 no longer has the "drush" command that installs a site.
    ddev composer require "drush/drush:^13"
    keep_login ddev drush site:install --site-name="$name" --account-name=admin -y
    # The default front page answers "Access denied" to a visitor.
    ddev drush config:set system.site page.front /user/login -y
    ;;
wordpress)
    ddev config --project-type=wordpress --project-name="$name"
    ddev start -y
    ddev wp core download
    # DDEV expands $DDEV_PRIMARY_URL inside the container.
    # shellcheck disable=SC2016
    keep_login ddev wp core install --url='$DDEV_PRIMARY_URL' --title="$name" \
        --admin_user=admin --admin_email=admin@example.com --skip-email
    ;;
*)
    echo "Unknown kind: $kind" >&2
    exit 2
    ;;
esac
echo "The site is ready. The admin name and password are in $login"
