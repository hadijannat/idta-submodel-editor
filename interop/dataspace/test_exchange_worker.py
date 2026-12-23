# SPDX-License-Identifier: MPL-2.0
"""The installed worker: two processes with a settings file each, over HTTP and TLS.

The connectors, the registry and the repository are simulated behind one address for
each side, which is what stands between a worker and them in the lab as well.
"""

import copy
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

import exchange_worker as X
import inspector
import keys
import lifetime
import wire
from app.services.exchange import operations
from inspection import box, ledger
from inspection.claims import parse
from simulated import KEY, SHELL, SIDES, Lab, approve
from transport import TransportError
from test_replacement import FakeBasyx

HERE = Path(__file__).resolve().parent


class Now(Lab):
    """The simulated connectors, in real time."""

    @property
    def clock(self):
        return int(time.time())

    @clock.setter
    def clock(self, _):
        pass


class Stand:
    def __init__(self, tmp, patch):
        self.tmp, self.gone = tmp, []
        # The path of a local socket may have about a hundred letters.
        self.short = tempfile.TemporaryDirectory(prefix="s", dir="/tmp")
        self.lab = Now(tmp / "lab", patch, repo=FakeBasyx())
        self.lab.edc.now = lambda: int(time.time())
        self.running, self.one, self.asked = [], threading.Lock(), []
        self.fronts = {r: self.front(r) for r in SIDES}
        where = Path(self.short.name) / "i"
        self.running.append(inspector.serve(Box(self.lab.signer), where))
        self.inspector = f"unix://{where}"
        self.port = self.free()
        self.files = {r: self.settings(r) for r in SIDES}
        self.processes = {}

    def front(self, role):
        lab = self.lab

        def answer(method, path, headers, body):
            url = "http:/" + path
            self.asked.append((role, method, url))
            if url.endswith("?limit=1"):  # the simulated services know no such list
                return 200, "application/json", b'{"result": []}'
            key = headers.get("X-Api-Key")
            assert key is None or key == KEY
            inside = f"{role}:8188", "supplier:8185"
            one = lab.edc if url.split("/")[2] in inside else lab.services
            with self.one:
                given = dict(headers.items())
                status, more, raw = one.request(role, method, url, body, given)
            more = {k.lower(): v for k, v in more.items()}
            more.pop("content-length", None)
            kind = more.pop("content-type", "application/json")
            return status, kind, raw or b"", tuple(more.items())

        self.running.append(wire.Listener(("127.0.0.1", 0), answer).start())
        return f"http://127.0.0.1:{self.running[-1].server_address[1]}"

    @staticmethod
    def free():
        import socket

        with socket.create_server(("127.0.0.1", 0)) as s:
            return s.getsockname()[1]

    def settings(self, role):
        root, front = self.lab.tmp / role, self.fronts[role]
        for folder in (root / "keys", root / "keys" / role):
            os.chmod(folder, 0o700)
        file = root / "keys" / role / "management.key"
        file.write_text(KEY)
        os.chmod(file, 0o600)
        given = {
            "side": role,
            "organization": role,
            "store": str(root / "x"),
            "database": None,
            "keys": str(root / "keys"),
            "ca": None,
            "addresses": {
                "connector": f"{front}/{role}:8188/management",
                "registry": f"{front}/dtr:8080",
            },
        }
        if role == "supplier":
            os.chmod(root, 0o700)
            cert, key = keys.tls(self.tmp)
            pem = self.tmp / "buyer.pem"
            pem.write_bytes(self.lab.signer.public_pem)
            given["addresses"]["repository"] = f"{front}/basyx:8081"
            given["files"] = str(root)
            given["receipts"] = {
                "listen": f"127.0.0.1:{self.port}",
                "certificate": str(cert),
                "key": str(key),
                "ledger": str(self.tmp / "in"),
                "buyerKey": str(pem),
                "forbidden": [],
            }
        else:
            os.chmod(root / "keys" / role / "private.json", 0o600)
            given["addresses"]["download"] = f"{front}/supplier:8185/public"
            given["partnerCa"] = str(self.tmp / "tls-cert.pem")
            given["partner"] = f"https://127.0.0.1:{self.port}"
            given["inspector"] = self.inspector
            given["outbox"] = str(self.tmp / "out")
        return self.write(role, given)

    def write(self, name, given):
        file = self.tmp / f"{name}.json"
        file.unlink(missing_ok=True)
        file.touch(mode=0o600)
        file.write_text(json.dumps(given))
        return file

    def change(self, role, **parts):
        given = json.loads(self.files[role].read_text())
        self.write(role, given | parts)

    def command(self, role, *args):
        """One act of a person. The exit code and the last line it printed."""
        done = subprocess.run(
            [sys.executable, HERE / "exchange_worker.py", self.files[role], *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert not done.stderr, done.stderr
        return done.returncode, json.loads(done.stdout.splitlines()[-1])

    def start(self, role):
        log = self.tmp / f"{role}.log"
        with log.open("a") as out:
            self.processes[role] = subprocess.Popen(
                [sys.executable, HERE / "exchange_worker.py", self.files[role], "run"],
                stdout=out,
                stderr=out,
            )

    def end(self, role, how=signal.SIGTERM):
        p = self.processes.pop(role)
        p.send_signal(how)
        return p.wait(30)

    def lines(self, role):
        found = (self.tmp / f"{role}.log").read_text().splitlines()
        return [json.loads(x) for x in found]

    def wait(self, role, kind, state="confirmed", seconds=60):
        end = time.monotonic() + seconds
        while getattr(self.lab, role).states().get(kind) != state:
            for name, p in self.processes.items():
                assert p.poll() is None, (self.tmp / f"{name}.log").read_text()
            assert time.monotonic() < end, self.lines(role)[-3:]
            time.sleep(0.1)

    def close(self):
        for p in self.processes.values():
            p.kill()
            p.wait()
        for listener in self.running:
            listener.stop()
        self.short.cleanup()


class Box:
    """The simulated signer with the one call that only the real container has."""

    def __init__(self, signer):
        self.signer, self.held = signer, []

    def __getattr__(self, name):
        return getattr(self.signer, name)

    def hold(self, order):
        from app.services.exchange.store import sha

        self.held.append(sha(order))
        return self.held[-1]


@pytest.fixture
def stand(tmp_path, monkeypatch):
    (tmp_path / "lab").mkdir()
    made = Stand(tmp_path.resolve(), monkeypatch)
    yield made
    made.close()


def order(stand):
    lab, file = stand.lab, stand.tmp / "order.json"
    file.write_bytes(lab.order)
    code, out = stand.command("buyer", "look", SHELL)
    assert code == 0 and out["offer"]["revision"] == lab.revision
    args = "obtain", SHELL, "--revision", lab.revision
    code, out = stand.command("buyer", *args, "--order", str(file), "--by", "qa")
    assert (code, out["event"]) == (0, "ordered"), out


def test_two_processes_carry_out_one_exchange(stand):
    """Each is killed once on the way and one is stopped, and it changes nothing."""
    lab = stand.lab
    stand.start("supplier")
    stand.wait("supplier", "offer")
    code, out = stand.command("buyer", "check")
    assert (code, out["problems"], out["adopted"]) == (0, [], True)
    order(stand)
    stand.start("buyer")
    stand.wait("buyer", "transfer")
    stand.end("supplier", signal.SIGKILL)
    stand.start("supplier")
    stand.wait("buyer", "receive")
    assert stand.end("buyer") == 0
    assert stand.lines("buyer")[-1]["event"] == "stopped"
    stand.start("buyer")
    for role in SIDES:
        stand.wait(role, "inspect")
    results = [getattr(lab, r).last("inspect")["result"] for r in SIDES]
    assert results[0]["receiptId"] == results[1]["receiptId"]
    assert lab.inbox.count() == 0 and lab.signer.runs == 1
    assert [s[2] for s in lab.edc.sent].count("/v3/contractnegotiations") == 1
    assert [s[2] for s in lab.edc.sent].count("/v3/transferprocesses") == 1
    for role in SIDES:  # and nobody asked at the other's door
        other = {"supplier": "http://buyer:", "buyer": "http://basyx:"}[role]
        assert not [u for r, _, u in stand.asked if r == role and u.startswith(other)]
        text = (stand.tmp / f"{role}.log").read_text()
        assert KEY not in text and "Traceback" not in text
    code, out = stand.command("buyer", "history", lab.revision)
    assert code == 0 and len(out["operations"]) == 7


def test_a_connector_that_lost_its_records_stops_the_worker_until_a_person_acts(stand):
    lab = stand.lab
    stand.start("supplier")
    stand.wait("supplier", "offer")
    lab.edc.lose("supplier")
    end = time.monotonic() + 30
    while stand.lines("supplier")[-1].get("reason") != "not-adopted":
        assert time.monotonic() < end, stand.lines("supplier")[-1]
        time.sleep(0.1)
    code, out = stand.command("supplier", "adopt")
    assert (code, out["event"]) == (0, "adopted")
    assert lifetime.ID in lab.edc.offered["assets"]


def test_a_new_store_takes_its_connector_by_itself(stand):
    fresh = stand.tmp / "fresh"
    fresh.mkdir(mode=0o700)
    stand.lab.edc.lose("supplier")
    stand.change("supplier", store=str(fresh))
    stand.start("supplier")
    end = time.monotonic() + 30
    while not any(x["event"] == "adopted" for x in stand.lines("supplier")):
        assert time.monotonic() < end, stand.lines("supplier")
        time.sleep(0.1)


def test_a_buyer_decides_on_its_own_and_the_supplier_in_its_studio(stand):
    code, out = stand.command("supplier", "give-up", "0" * 64, "--by", "x")
    assert (code, out["error"]) == (2, "the supplier decides in Supplier Studio")
    code, out = stand.command("buyer", "look", SHELL)
    assert (code, out["offer"]) == (0, None)
    file = stand.tmp / "order.json"
    file.write_bytes(stand.lab.order)
    args = "obtain", SHELL, "--revision", "0" * 64, "--order", str(file), "--by", "x"
    code, out = stand.command("buyer", *args)
    assert (code, out["error"]) == (2, "this revision is not offered")


def test_check_names_what_does_not_work(stand):
    stand.running[0].stop()  # the supplier's address
    code, out = stand.command("supplier", "check")
    named = {p.split(":")[0] for p in out["problems"]}
    assert code == 1 and named == {"connector", "registry", "repository"}
    code, out = stand.command("buyer", "check")  # no supplier is listening yet
    assert code == 1 and [p.split(":")[0] for p in out["problems"]] == ["partner"]


# --- settings that are refused --------------------------------------------------------


def wrong(stand, role, act):
    given = json.loads(stand.files[role].read_text())
    act(given)
    stand.write(role, given)
    with pytest.raises(X.Unusable) as caught:
        X.site(X.read(stand.files[role]))
    return str(caught.value)


@pytest.mark.parametrize(
    "role, act, named",
    [
        ("buyer", lambda g: g.pop("store"), "missing ['store']"),
        ("buyer", lambda g: g.update(stroe=1), "unknown ['stroe']"),
        ("buyer", lambda g: g.update(side="both"), "side"),
        ("buyer", lambda g: g["addresses"].update(repository="x"), "['repository']"),
        ("supplier", lambda g: g["addresses"].update(download="x"), "['download']"),
        ("supplier", lambda g: g["addresses"].pop("repository"), "['repository']"),
        ("buyer", lambda g: g["addresses"].update(registry="http://dtr:1"), "https"),
        ("buyer", lambda g: g["addresses"].update(registry=5), "addresses"),
        ("buyer", lambda g: g.update(partner="http://supplier/"), "https"),
        ("buyer", lambda g: g.update(store="x"), "full path"),
        ("buyer", lambda g: g.update(keys=g["store"]), "keys"),
        ("supplier", lambda g: g["receipts"].pop("forbidden"), "['forbidden']"),
        ("supplier", lambda g: g["receipts"].update(buyerKey="/none"), "buyerKey"),
    ],
)
def test_settings_that_are_not_clear_are_refused(stand, role, act, named):
    assert named in wrong(stand, role, act)


def test_the_partners_certificate_opens_nothing_of_ones_own(stand):
    given = json.loads(stand.files["buyer"].read_text())
    pretending = f"https://127.0.0.1:{stand.port}"  # answers with that certificate
    given["addresses"]["connector"] = pretending
    made = X.site(given)
    desk = X.open_desk(
        *[g := json.loads(stand.files["supplier"].read_text()), X.site(g)]
    )
    try:
        assert made.partner.look("0" * 64) is None
        with pytest.raises(X.W.TransportError, match="SSLCertVerificationError"):
            X.W.life(made)
    finally:
        desk.stop()


def test_settings_others_can_read_are_refused(stand):
    os.chmod(stand.files["buyer"], 0o644)
    with pytest.raises(X.Unusable, match="this user alone"):
        X.read(stand.files["buyer"])
    code, out = stand.command("buyer", "run")
    assert (code, out["event"]) == (2, "refused")


@pytest.mark.parametrize("name", ["store", "keys"])
def test_folders_others_can_enter_are_refused(stand, name):
    given = json.loads(stand.files["buyer"].read_text())
    os.chmod(given[name], 0o755)
    with pytest.raises(X.Unusable, match=name):
        X.site(given)


@pytest.mark.parametrize("listen", ["8443", ":8443", "127.0.0.1:x", "192.0.2.1:1"])
def test_a_desk_that_cannot_open_is_refused(stand, listen):
    given = json.loads(stand.files["supplier"].read_text())
    given["receipts"]["listen"] = listen
    with pytest.raises(X.Unusable):
        X.open_desk(given, X.site(given))


# --- the run loop ---------------------------------------------------------------------


def test_a_defect_in_one_step_does_not_stop_the_worker(stand, monkeypatch):
    stop, said, real = threading.Event(), [], X.W.tick
    monkeypatch.setattr(X, "IDLE", 0.01)
    monkeypatch.setattr(X, "say", lambda **k: said.append(k))

    def tick(site, owner):
        if len([s for s in said if s.get("event") == "step"]) == 1:
            stop.set()
            return real(site, owner)
        raise KeyError("something nobody thought of")

    monkeypatch.setattr(X.W, "tick", tick)
    X.run(json.loads(stand.files["supplier"].read_text()), stop)
    steps = [(s["outcome"], s.get("error")) for s in said if s["event"] == "step"]
    assert steps[0] == ("defect", "KeyError") and steps[1][0] == "confirmed"
    assert said[-1]["event"] == "stopped"


def test_a_wait_that_lasts_is_told_once(stand, monkeypatch):
    stop, said, count = threading.Event(), [], []
    monkeypatch.setattr(X, "IDLE", 0.01)
    monkeypatch.setattr(X, "say", lambda **k: said.append(k))

    def tick(*_):
        count.append(1)
        if len(count) == 9:
            stop.set()
        return {"kind": None, "outcome": "waiting", "reason": "transport"}

    monkeypatch.setattr(X.W, "tick", tick)
    X.run(json.loads(stand.files["supplier"].read_text()), stop)
    assert len([s for s in said if s["event"] == "step"]) == 1


# --- the receipt desk over TLS --------------------------------------------------------


@pytest.fixture
def desk(stand):
    stand.lab.upto("buyer", "inspect")
    given = json.loads(stand.files["supplier"].read_text())
    given["receipts"]["ledger"] = str(stand.lab.tmp / "in")
    listener = X.open_desk(given, X.site(given))
    far = X.receipts.Far(
        f"https://127.0.0.1:{stand.port}", str(stand.tmp / "tls-cert.pem")
    )
    yield stand.lab, far
    listener.stop()


def test_a_receipt_crosses_and_is_accepted_only_by_the_suppliers_worker(desk):
    lab, far = desk
    lab.buyer.use(partner=far)
    assert lab.buyer.do("inspect", "waiting")["reason"] == "receipt-held"
    (raw,) = lab.outbox.about(lab.revision)
    rid = parse(raw)["body"]["receiptId"]
    assert far.look(rid)["state"] == "held" and far.take(raw)["state"] == "held"
    lab.supplier.finish("inspect")
    assert far.look(rid)["state"] == "accepted"
    end = time.monotonic() + 30
    while lab.buyer.states()["inspect"] != "confirmed":
        assert time.monotonic() < end
        lab.buyer.tick()
        time.sleep(0.2)


def test_the_desk_refuses_without_a_reason(desk):
    lab, far = desk
    lab.buyer.use(partner=far)
    lab.buyer.tick()
    (raw,) = lab.outbox.about(lab.revision)
    changed = copy.deepcopy(parse(raw))
    changed["body"]["issuedAt"] += 1
    ask = {"ca": far.ca, "headers": {"Content-Type": "application/json"}}
    for body in (X.canonical(changed).encode(), b"{}", b"[", b"\xff", b""):
        status, _, said = wire.ask(far.url, "POST", "/receipts", body, **ask)
        assert (status, said) == (422, b"{}"), body
    try:  # refused by its length alone, perhaps while it is still being sent
        status, *_ = wire.ask(far.url, "POST", "/receipts", b"a" * 65537, **ask)
        assert status == 413
    except TransportError as exc:
        assert "BrokenPipe" in str(exc) or "ConnectionReset" in str(exc)
    status, *_ = wire.ask(far.url, "POST", "/receipts", raw, ca=far.ca)
    assert status == 415
    for method, path in (("GET", "/receipts"), ("DELETE", "/receipts/" + "0" * 64)):
        assert wire.ask(far.url, method, path, ca=far.ca)[0] == 404
    assert far.look("0" * 64) is None and lab.inbox.count() == 1


def test_a_full_desk_says_later_and_not_never(desk, monkeypatch):
    lab, far = desk
    monkeypatch.setattr(ledger, "MOST", 0)
    lab.buyer.use(partner=far)
    out = lab.buyer.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "transport")
    assert "503" in out["error"] and lab.inbox.count() == 0


def test_the_log_says_that_receipts_were_turned_away(stand, monkeypatch):
    stop, said = threading.Event(), []
    monkeypatch.setattr(X, "IDLE", 0.01)
    monkeypatch.setattr(X, "say", lambda **k: said.append(k))
    given = json.loads(stand.files["supplier"].read_text())
    url, ca = f"https://127.0.0.1:{stand.port}", str(stand.tmp / "tls-cert.pem")
    count = []

    def tick(*_):
        count.append(1)
        if len(count) < 4:
            assert wire.ask(url, "POST", "/receipts", b"{}", ca=ca)[0] == 415
        if len(count) == 9:
            stop.set()

    monkeypatch.setattr(X.W, "tick", tick)
    X.run(given, stop)
    told = [s["total"] for s in said if s["event"] == "receipts-turned-away"]
    assert told == [1]  # and not again within the minute


# --- the inspector as a service --------------------------------------------------------


@pytest.mark.parametrize(
    "why, kind",
    [
        ("not-passed", "conflict"),
        ("pins-mismatch", "conflict"),
        ("order-not-held", "waiting"),
        ("other", "waiting"),
    ],
)
def test_a_product_that_fails_the_inspection_ends_the_step(
    stand, monkeypatch, why, kind
):
    """Said by the container with exit code 3. Any other end of it is tried again."""
    lab = stand.lab
    said = subprocess.CompletedProcess([], 3, json.dumps({"refused": why}).encode())
    monkeypatch.setattr(box.runtime, "_local_only", lambda: None)
    monkeypatch.setattr(box.subprocess, "run", lambda *a, **k: said)
    real = box.Buyer(stand.tmp, b"")
    real.volume, real.public_pem = "v", lab.signer.public_pem
    where = Path(stand.short.name) / "real"
    stand.running.append(inspector.serve(real, where))
    lab.upto("buyer", "inspect")
    lab.buyer.use(box=inspector.Remote(f"unix://{where}"))
    out = lab.buyer.tick()
    assert (out["kind"], out["outcome"], out["reason"]) == (
        "inspect",
        kind,
        "receipt-refused",
    )
    assert why in out["error"]
    said.returncode = 1
    with pytest.raises(TransportError, match="503"):
        lab.buyer.site.box.candidate(b"x", "0" * 64)


@pytest.mark.parametrize("volume", ["x,volume-opt=device=/", "other", ""])
def test_the_inspector_uses_only_a_volume_it_made(tmp_path, volume):
    home = tmp_path / "h"
    home.mkdir(mode=0o700)
    state = home / "buyer.json"
    state.touch(mode=0o600)
    state.write_text(json.dumps({"volume": volume, "pem": ""}))
    args = [HERE / "inspector.py", "--kit", tmp_path, "--home", home]
    done = subprocess.run([sys.executable, *args], capture_output=True, timeout=30)
    assert done.returncode == 2 and b"names no volume" in done.stderr


@pytest.mark.parametrize("name", ["ca", "partnerCa"])
@pytest.mark.parametrize(
    "file_mode, folder_mode, link",
    [(0o666, 0o755, 0), (0o1666, 0o755, 0), (0o644, 0o777, 0), (0o644, 0o777, 1)],
)
def test_an_authority_that_others_can_change_is_not_used(
    stand, name, file_mode, folder_mode, link
):
    """Neither the file nor a folder in which it, or a link to it, could be replaced."""
    folder, safe = stand.tmp / "open", stand.tmp / "safe"
    folder.mkdir()
    safe.mkdir(mode=0o755)
    file = (safe if link else folder) / "authority.pem"
    file.write_bytes((stand.tmp / "tls-cert.pem").read_bytes())
    os.chmod(file, file_mode)
    if link:
        (folder / "link.pem").symlink_to(file)
        file = folder / "link.pem"
    os.chmod(folder, folder_mode)
    stand.change("buyer", **{name: str(file)})
    code, out = stand.command("buyer", "check")
    assert code == 2 and "others can change" in out["error"]
    os.chmod(folder, 0o1777)  # as /tmp: nobody else can replace a file there
    os.chmod(file, 0o644)
    assert "others can change" not in str(stand.command("buyer", "check")[1])


def test_the_partners_authority_vouches_for_the_download_and_no_own_service(
    stand, monkeypatch
):
    made, trusted = X.site(X.read(stand.files["buyer"])), []

    def ask(where, method, path, body, headers, ca):
        trusted.append(ca)
        return 200, "", b""

    monkeypatch.setattr(X.wire, "ask", ask)
    made.services.request("GET", X.AUD)
    made.services.request("GET", "http://dtr:8080/")
    assert trusted == [str(stand.tmp / "tls-cert.pem"), None]


def test_an_approval_reaches_a_running_supplier(stand):
    """Supplier Studio writes to the same store while the worker runs."""
    lab = stand.lab
    stand.start("supplier")
    stand.wait("supplier", "offer")
    with lab.supplier.store.tx() as c:
        args = lab.revision, "withdraw", {"by": "qa"}, lab.supplier.life, lab.clock
        operations.enqueue(c, "supplier", *args)
    stand.wait("supplier", "withdraw", "requested")
    end = time.monotonic() + 30
    while lab.edc.offered["contractdefinitions"]:
        assert time.monotonic() < end
        time.sleep(0.1)
    assert approve(lab.pins)["revision"] == lab.revision
