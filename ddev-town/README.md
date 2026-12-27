# DDEV town, prototype

FreeUnit runs on the host and shows your DDEV projects. A project is a village,
its services (website, database, test mail) are houses. The page starts and
stops villages and builds new ones with Drupal 11 or WordPress.

Tested on 2026-12-27 on Linux with FreeUnit 1.37.3 (built from main), its
Python module and DDEV 1.25.6. Not tested on macOS, or on Windows with WSL2.
The WordPress download step (`ddev wp core download`) was not tested: the test
machine could not reach wordpress.org. The install step after it was.

1. Put the real folder in `path` in `unit.json`.
2. Run `unitd` as your own user, who may use Docker. DDEV refuses root.
3. `curl -X PUT --data-binary @unit.json --unix-socket SOCKET http://localhost/config`
4. Open http://127.0.0.1:8240/ . Bots read /town.json and /p/NAME.json .

    curl -d 'name=my-site&kind=drupal' http://127.0.0.1:8240/new
    curl -d 'name=my-site&action=stop' http://127.0.0.1:8240/do

New sites go to `~/ddev-town/NAME`. The admin name and password are in
`~/.ddev-town/NAME.login`; the page does not show them. The page cannot delete
or rebuild a site: run `ddev delete NAME`, then remove its folder.

The page has no password. Keep it on 127.0.0.1: access to it is access to DDEV.
Another port needs a change in `unit.json` and in `TOWN_HOSTS`.

Tests, with a stand-in for the `ddev` command:

    python3 -I -m unittest discover -s ddev-town/tests -v
