# DDEV town, prototype

FreeUnit runs on the host and shows your DDEV projects. A project is a village,
its services (website, database, test mail) are houses. The page starts and
stops villages, builds new ones with Drupal 11 or WordPress, and deletes those.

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

New sites go to `~/ddev-town/NAME`, or to `ddev/sites` in the folder of the town
if `FU_TOWN_DIR` names it. The admin name and password are in
`~/.ddev-town/NAME.login` (`ddev/state` in a town); the page does not show them.

`/map` gives the villages in the format of the town, `fu-map/1`, and
`/map?in=ddev:NAME` the houses and roads of one village.

## Deleting

The page deletes only the sites that it built, and asks to type the name:

    curl -d 'name=my-site&confirm=my-site' http://127.0.0.1:8240/delete

`ddev delete` removes the containers, volumes and built images of the site but
keeps its folder; `delete-site.sh` removes the folder too. If root in a container
made files there, the page shows the `sudo rm -rf` command and does not run it.
The shared DDEV images stay, because other projects use them: `ddev delete images`
removes the unused ones.

## Ordinary and rootless Docker

The page asks the `docker` command which kind runs and says so; `/town.json` has it
as `docker`. DDEV works the same on both. On ordinary Docker, access to the page is
close to administrator rights on the computer. On rootless Docker it is the rights
of your user. There, files that root in a container makes belong to your user.
Rootless needs ports 80 and 443 opened for users once, with sudo, or other ports for
the DDEV router; see the DDEV documentation. Podman is recognised, but DDEV on Podman
was not tested here.

The page has no password. Keep it on 127.0.0.1: access to it is access to DDEV.
Another port needs a change in `unit.json` and in `TOWN_HOSTS`.

Tests, with a stand-in for the `ddev` command:

    python3 -I -m unittest discover -s ddev-town/tests -v
