"""Sites of the owner in the town: Drupal and WordPress, for this computer only.

  site                     the sites and their addresses
  site add KIND [NAME]     KIND is drupal or wordpress; downloads it, installs it and starts it
  site remove NAME         takes it out of the town; its files stay

Each site has its own port on 127.0.0.1 and keeps its data in SQLite, so there is no database server.
All of it is in sites/NAME in the folder of the town: web/ with the code, and `login`.
A site runs behind walls that FreeUnit makes: it sees its own folder, no other files, no programs and no network.
"""

import hashlib
import io
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile

PORT = 8250                             # the first site; the next one takes the next free port
PHP = (8, 3)                            # Drupal 11 needs it
EXTENSIONS = ("dom", "gd", "mbstring", "pdo_sqlite", "simplexml", "tokenizer", "xml")
# What is downloaded is fixed here, with its hash: a change at the source is noticed and not run.
DRUPAL = ("https://ftp.drupal.org/files/projects/drupal-11.5.1.tar.gz",
          "dd7d466c044ac4df18acd0fdc331513c18bd3297205ab218f43837ea8bbfdc21")
WORDPRESS = ("https://github.com/WordPress/WordPress", "7.2", "911ec97ba04253128a0d7c90a0dad65341a33ca4")
SQLITE = ("https://github.com/WordPress/sqlite-database-integration/releases/download/v3.2.1/plugin-sqlite-database-integration.zip",
          "945a66a5cab91a45c85941ed217e3b6780a00f3a64f513394f125dabaa4b1868")
WALLS = ("cgroup", "credential", "mount", "network", "pid", "uname")
KINDS = {"drupal": "/user/login", "wordpress": "/"}      # a page that everybody may open; a new Drupal keeps its front page for its owner


class Failed(Exception):
    """The text is for the owner."""


# ---------- PHP ----------

def php_problem():
    """What is wrong with the command `php`, which installs a site, or ""."""
    program = shutil.which("php")
    if not program:
        return "the command php is missing"
    done = subprocess.run([program, "-r", 'echo PHP_VERSION, "\\n", implode("\\n", get_loaded_extensions());'],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True)
    version, *loaded = done.stdout.lower().split("\n")
    numbers = re.match(r"(\d+)\.(\d+)", version)
    if done.returncode or not numbers:
        return "the command php does not work"
    if (int(numbers[1]), int(numbers[2])) < PHP:
        return f"PHP {version} is too old, a site needs {PHP[0]}.{PHP[1]}"
    missing = [name for name in EXTENSIONS if name not in loaded]
    return f"PHP has no {', '.join(missing)}" if missing else ""


def run_php(web, args, text=None, env=None):
    done = subprocess.run(["php", "-d", "memory_limit=512M", *args], cwd=web, input=text, env={**os.environ, **(env or {})},
                          capture_output=True, text=True)
    if done.returncode:
        raise Failed("the installation failed: " + (done.stderr.strip() or done.stdout.strip())[-1500:])
    return done.stdout


# ---------- downloads ----------

def fetch(url, digest):
    try:
        with urllib.request.urlopen(url, timeout=60) as answer:
            data = answer.read()
    except OSError as why:
        raise Failed(f"{url}: {why}") from None
    if hashlib.sha256(data).hexdigest() != digest:
        raise Failed(f"{url} is not the file that was checked for the town, so it was not used")
    return io.BytesIO(data)


def get_drupal(web):
    with tarfile.open(fileobj=fetch(*DRUPAL)) as tar:
        # Python 3.9 to 3.11 have the filter only in their later releases; the hash says what the file is.
        tar.extractall(web, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    lift(web)


def get_wordpress(web):
    url, tag, commit = WORDPRESS
    if subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", tag, "-c", "advice.detachedHead=false", url, web]).returncode:
        raise Failed("the download of WordPress failed")
    head = subprocess.run(["git", "-C", web, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    if head != commit:
        raise Failed(f"WordPress {tag} is not the one that was checked for the town, so it was not used")
    shutil.rmtree(os.path.join(web, ".git"))
    plugins = os.path.join(web, "wp-content", "plugins")
    with zipfile.ZipFile(fetch(*SQLITE)) as archive:
        archive.extractall(plugins)
    # db.copy looks for the plugin under this name.
    plugin = os.path.join(plugins, "sqlite-database-integration")
    os.rename(os.path.join(plugins, "plugin-sqlite-database-integration"), plugin)
    shutil.copy(os.path.join(plugin, "db.copy"), os.path.join(web, "wp-content", "db.php"))


def lift(folder):
    """An archive with one folder in it: its content moves up."""
    names = os.listdir(folder)
    if len(names) == 1:
        inner = os.path.join(folder, names[0])
        for name in os.listdir(inner):
            os.rename(os.path.join(inner, name), os.path.join(folder, name))
        os.rmdir(inner)


# ---------- installation: returns the user and the password ----------

def install_drupal(web, name, port):
    # Drupal makes the password itself, so that it is not in the list of processes.
    said = run_php(web, ["-d", "error_reporting=E_ALL&~E_DEPRECATED", "core/scripts/drupal", "install", "standard", "--site-name", name, "--no-ansi"])
    user, password = re.search(r"Username: *(\S+)", said), re.search(r"Password: *(\S+)", said)
    if not user or not password:
        raise Failed("Drupal was installed, but did not say its password")
    return user[1], password[1]


WP_CONFIG = """<?php
define('DB_NAME', 'wordpress');
define('DB_USER', '');
define('DB_PASSWORD', '');
define('DB_HOST', '');
define('DB_CHARSET', 'utf8mb4');
define('DB_COLLATE', '');
define('DB_PATH', dirname(__DIR__) . '/data/site.sqlite');
// Https comes only through a tunnel that the owner opened (share.py), under the name of the tunnel.
define('WP_HOME', ($_SERVER['HTTPS'] ?? '') === 'on' && preg_match('/^[a-z0-9.-]+$/', $_SERVER['HTTP_HOST'] ?? '')
  ? 'https://' . $_SERVER['HTTP_HOST'] : 'http://127.0.0.1:%d');
define('WP_SITEURL', WP_HOME);
%s
$table_prefix = 'wp_';
if (!defined('ABSPATH')) {
  define('ABSPATH', __DIR__ . '/');
}
require_once ABSPATH . 'wp-settings.php';
"""
WP_KEYS = [f"{a}{b}" for b in ("KEY", "SALT") for a in ("AUTH_", "SECURE_AUTH_", "LOGGED_IN_", "NONCE_")]
WP_INSTALL = """<?php
define('WP_INSTALLING', true);
require getcwd() . '/wp-load.php';
require ABSPATH . 'wp-admin/includes/upgrade.php';
add_filter('pre_wp_mail', '__return_true');
$made = wp_install(getenv('SITE_NAME'), 'admin', 'admin@example.com', false, '', getenv('SITE_PASSWORD'));
is_wp_error($made) and exit(1);
"""


def install_wordpress(web, name, port):
    os.mkdir(os.path.join(os.path.dirname(web), "data"), mode=0o700)
    keys = "\n".join(f"define('{key}', '{secrets.token_hex(32)}');" for key in WP_KEYS)
    with open(os.path.join(web, "wp-config.php"), "w", encoding="utf-8") as f:
        f.write(WP_CONFIG % (port, keys))
    password = secrets.token_urlsafe(12)
    run_php(web, [], text=WP_INSTALL, env={"SITE_NAME": name, "SITE_PASSWORD": password})
    return "admin", password


# ---------- the configuration of unitd ----------

def application(web):
    """Small for a small computer: no process while nobody looks, two at most.

    The folder of the site is the whole disk for it, so its paths are /web, /data and /tmp.  Its user, its processes and its
    network are its own too: it reaches neither the town nor a port or a socket of this computer, nor the internet.
    Where the system refuses these walls FreeUnit does not start the site.  The options of PHP are a second layer.
    """
    return {"type": "php", "processes": {"max": 2, "spare": 0, "idle_timeout": 60}, "working_directory": "/web",
            "isolation": {"rootfs": os.path.dirname(web), "namespaces": dict.fromkeys(WALLS, True),
                          "automount": {"tmpfs": False, "procfs": False}},      # /tmp stays on the disk: the sessions are there
            "options": {"admin": {
                "memory_limit": "256M", "open_basedir": "/web/:/data/:/tmp/",
                "sys_temp_dir": "/tmp", "upload_tmp_dir": "/tmp", "session.save_path": "/tmp",
                "disable_functions": "exec,passthru,pcntl_exec,popen,proc_open,shell_exec,system"}},
            "targets": {"direct": {"root": "/web"}, "index": {"root": "/web", "script": "index.php"}}}


def walls_problem():
    """Why this system may refuse the walls of a site, or "".  It is a guess for a site that does not start."""
    for name, bad in (("kernel/apparmor_restrict_unprivileged_userns", "1"), ("kernel/unprivileged_userns_clone", "0"), ("user/max_user_namespaces", "0")):
        try:
            with open("/proc/sys/" + name, encoding="ascii") as f:
                if f.read().strip() == bad:
                    return f"this system may refuse the walls of a site ({name.rpartition('/')[2]} is {bad}), see Sites in town/README.md"
        except OSError:
            pass
    return ""


def routes(kind, web, app):
    """No source of PHP and no data as a file: unitd would send a .php as it is."""
    closed = ["*/.*", "*.sqlite", "/wp-config.php", "/wp-content/uploads/*.php"]
    direct = ["*.php", "*.php/*", "/wp-admin/"]
    if kind == "drupal":
        closed = ["*/.*", "/vendor/*", "/composer.*", "/sites/*/files/*.php", "/sites/*/settings*.php",
                  *("*." + end for end in ("engine", "inc", "install", "module", "profile", "sh", "sql", "sqlite", "theme", "twig", "yml"))]
        direct = ["/core/install.php", "/update.php", "/update.php/*", "/core/authorize.php"]
    index = {"pass": f"applications/{app}/index"}
    return [{"match": {"uri": closed}, "action": {"return": 404}},
            {"match": {"uri": direct}, "action": {"pass": f"applications/{app}/direct"}},
            *([{"match": {"uri": ["/index.php", "/index.php/*"]}, "action": index},
               {"match": {"uri": ["*.php", "*.php/*"]}, "action": {"return": 404}}] if kind == "drupal" else []),
            # A link that a site makes in its folder leads nowhere outside of it.
            {"action": {"share": web + "$uri", "chroot": web, "index": "index.html", "fallback": index}}]


# ---------- commands ----------

class Sites:
    """`town` and `control` are Town and the functions of unitctl-town."""

    def __init__(self, town, control):
        self.town, self.control = town, control
        self.sites = town.settings.setdefault("sites", {})

    def web(self, name):
        return self.town.path("sites", name, "web")

    def start(self, name):
        site, app, to = self.sites[name], "site-" + name, self.town.settings["socket"]
        if not isinstance(self.control.ask(to, "GET", "/config/routes")[1], dict):
            self.control.put(to, "/config/routes", {})
        os.makedirs(self.town.path("sites", name, "tmp"), mode=0o700, exist_ok=True)
        self.control.put(to, f"/config/applications/{app}", application(self.web(name)))
        self.control.put(to, f"/config/routes/{app}", routes(site["kind"], self.web(name), app))
        self.control.put(to, f"/config/listeners/127.0.0.1:{site['port']}", {"pass": f"routes/{app}"})

    def stop(self, name):
        to, app = self.town.settings["socket"], "site-" + name
        for address in (f"listeners/127.0.0.1:{self.sites[name]['port']}", f"routes/{app}", f"applications/{app}"):
            self.control.ask(to, "DELETE", "/config/" + address)

    def show(self):
        for name, site in self.sites.items():
            code = self.control.page(site["port"], KINDS[site["kind"]])
            why = walls_problem() if code == 503 else ""
            print(f"{name:8} {site['kind']}, {'up' if code == 200 else f'answers {code}' if code else 'down'}, http://127.0.0.1:{site['port']}/{', ' + why if why else ''}")

    def add(self, kind, name):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
            raise Failed("a name has 1 to 32 characters: a-z, 0-9 and -, and starts with a letter")
        folder = self.town.path("sites", name)
        if name in self.sites or os.path.exists(folder):
            raise Failed(f"there is a site {name} in {folder}, choose another name: site add {kind} NAME")
        taken = {site["port"] for site in self.sites.values()}
        port = next(p for p in range(PORT, 65535) if p not in taken and self.control.free(p))
        os.makedirs(self.town.path("sites"), mode=0o700, exist_ok=True)
        # Made beside its place and moved there whole, before anything writes the path down.
        with tempfile.TemporaryDirectory(dir=self.town.path("sites"), prefix=".new-") as fresh:
            made = os.path.join(fresh, "site")
            web = os.path.join(made, "web")
            os.makedirs(web)
            print(f"1 of 3   downloading {kind}, some minutes on a slow line", flush=True)
            {"drupal": get_drupal, "wordpress": get_wordpress}[kind](web)
            print("2 of 3   installing, up to some minutes", flush=True)
            user, password = {"drupal": install_drupal, "wordpress": install_wordpress}[kind](web, name, port)
            with open(os.open(os.path.join(made, "login"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                f.write(f"address  http://127.0.0.1:{port}/\nuser     {user}\npassword {password}\n")
            os.rename(made, folder)
        print("3 of 3   starting\n", flush=True)
        self.sites[name] = {"kind": kind, "port": port}
        try:
            self.start(name)
            code = self.control.page(port, KINDS[kind], 120)
        except (RuntimeError, OSError) as why:
            code = str(why)
        if code != 200:
            self.stop(name)
            del self.sites[name]
            why = walls_problem()
            raise Failed(f"the site answers {code or 'nothing'}{', ' + why if why else ''}, see {self.town.path('unit', 'unit.log')}; its files are in {folder}")
        self.town.save()
        print(f"Open     http://127.0.0.1:{port}/\n         Only this computer can open it.")
        print(f"Sign in  http://127.0.0.1:{port}/{'user/login' if kind == 'drupal' else 'wp-login.php'}\n         user {user}, password {password}")
        print(f"         Both are kept in {os.path.join(folder, 'login')}")

    def remove(self, name):
        if name not in self.sites:
            raise Failed(f"there is no site {name}")
        self.stop(name)
        del self.sites[name]
        self.town.save()
        print(f"{name} is out of the town. Its files stay in {self.town.path('sites', name)}; delete that folder when you do not need them.")
