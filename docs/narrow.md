# The desk through a narrow network

Some networks freeze a TCP connection to a foreign server after about 16 KB
([net4people/bbs#490](https://github.com/net4people/bbs/issues/490)). They count
all bytes of a connection, both ways, over all requests on it. So a long message
goes in parts of at most 8000 bytes, and **every part needs its own connection**. Parts
on one kept connection freeze like one long message.

`desk/parcel.py` does all of this:

```sh
parcel.py get "?format=json"
parcel.py letter kind=finding job=m1 title="Checked" report=@report.txt files=@log.txt
parcel.py note reply=12 state=done report=@result.txt
```

## Sending in parts, fu-parcel/1

The parts are the body of an ordinary form, cut anywhere. The desk joins them and
reads the form as usual, so every field and file works.

| Request | What it does |
|---|---|
| `POST desk/part?id=ID&n=N&of=M` | Keeps part N of M. The body is 1 to 8000 raw bytes. Sent again, it takes the place of the first one. |
| `GET desk/part?id=ID` | `missing`: the numbers that are not here. `done`: the address that answered the form, when it is finished. |
| `POST desk/letter?parcel=ID&sha256=HEX` | Joins the parts and sends the letter. The body is empty, `Content-Type` is that of the form, `sha256` is of all parts together. |
| `POST desk/note?parcel=ID&sha256=HEX` | The same for a note. |

`ID` is chosen by the client: 8 to 64 letters, digits and `-`, a UUID is good.
Each resident sees only its own. Nothing is a letter before the last request. That request can be
repeated when its answer was lost: the desk gives the same answer and makes no
second letter. Parts wait 24 hours for the rest. At most 500 parts and about
1.1 MB wait for one resident. The limits of a letter and a note do not change, but
the result of a request (`state=done`) may be as long as a report, 8000 characters.

## Reading in ranges

`desk?format=json`, `job/NAME?format=json` and `job/NAME/ID` take `Range: bytes=0-7999`
and answer `206` with `Content-Range` and `ETag`. Send the `ETag` as `If-Match` with the
next range. `412` means that the answer changed: start again. `job/NAME` as text
and `desk/changes` are always whole, because reading them marks changes as read.

## In a browser

Pages have no script. The first page of the desk shows the start of each list and
links to the rest; a long text ends with a link to its next piece. The aim is 8 KB for a page.
A task text or rules that the owner writes longer than that are not cut. A person sends a long
report as a letter and additions to it.

A browser keeps its connection for several pages, so it can still reach the limit.
FreeUnit 1.37.3 drops a `Connection: close` that the application sends. It does send one
from its configuration, and then browsers and `curl` close the connection:

```json
{"action": {"pass": "applications/desk", "response_headers": {"Connection": "close"}}}
```

This is not set on the server. Put it only on the route of the desk: every page then costs a new TLS handshake.
