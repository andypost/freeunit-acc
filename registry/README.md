# Registry: machines, services, access and spending

`build.py` reads four files from a private directory and writes one
`state.json`. The page shows it. Nothing here can change a machine or an
account: records are changed by a commit in the private repository.

[example/](example/) is a made-up registry. Never commit real records to this
repository.

| File | One record is | Fields |
|---|---|---|
| `machines.yml` | a machine | `id` (required), `provider`, `purpose`, `owner`, `status` (`active`, `idle`, `planned`, `off`), `price`, `currency`, `per` (`month`, `year`, or `use` for a service that is paid by use), `payer`, `renews`, `secret_at`, `notes` |
| `services.yml` | an account or an API | the same, and `cap`, `cap_per` (`month` or `total`) |
| `access.yml` | who may do what where | `who`, `target` (an `id`), `rights` (these three are required), `via`, `until`, `notes` |
| `spending.csv` | one payment or one day of use | `date,service,amount,currency,note`; `service` is any `id` |

- `price: 0` is shown as free. No `price` is shown as "not known" and counted.
- `secret_at` says where a secret is kept, for example an entry of a password
  manager. The secret itself is refused: `build.py` stops on common token
  formats and on long random strings. This is a safety net and does not find
  every password.
- A limit is `low` from 80 % and `over` from 100 %. The page only shows it. Set
  the real limit at the provider: a record does not stop spending.
- `spending.csv` is written by hand or by a job. The page is as right as the file.

## Run

Needs Python 3.9 or newer and PyYAML.

```sh
registry/build.py /path/to/private/registry /srv/control-private/www/state.json \
  --records-url https://gitlab.example/me/registry
```

Copy the three files of `assets/` next to `state.json` and load
[static/private.json](../static/private.json) into FreeUnit. It listens on
`127.0.0.1:8099` and answers only to the host names `127.0.0.1` and
`localhost`, so that a web page cannot reach it through its own domain name.
The state has mode 0640: put the user of the FreeUnit router in the group of
the directory. Every user of that machine can open the page, so run it on a
machine of your own. From another machine use a tunnel:

```sh
ssh -N -L 8099:127.0.0.1:8099 my-server
```

Run `build.py` after each change and once a day. The page calls the state stale
after 26 hours.

## Test

```sh
python3 registry/test_build.py
```
