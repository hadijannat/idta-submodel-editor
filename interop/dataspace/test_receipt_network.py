# SPDX-License-Identifier: MPL-2.0
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from inspection.attest import network_isolated

DOWN = {
    "sit0": "0x80",
    "tunl0": "0x80",
    "gre0": "0x80",
    "gretap0": "0x1002",
    "ip6tnl0": "0x80",
}
HDR = "Iface\tDestination\tGateway\tFlags\n"


def build(tmp, devs, route="", v6r=None, inet6=None, bonding=True):
    sysn, proc = tmp / "sys", tmp / "proc"
    sysn.mkdir()
    proc.mkdir()
    for n, (fl, op) in devs.items():
        d = sysn / n
        d.mkdir()
        (d / "flags").write_text(fl + "\n")
        (d / "operstate").write_text(op + "\n")
    if bonding:
        (sysn / "bonding_masters").write_text("\n")
    (proc / "route").write_text(HDR + route)
    (proc / "ipv6_route").write_text(
        v6r if v6r is not None else "0" * 32 + " 80 x x x x x x x lo\n"
    )
    (proc / "if_inet6").write_text(
        inet6 if inet6 is not None else "0" * 31 + "1 01 80 10 80       lo\n"
    )

    def idx():
        return list(enumerate(devs, 1))

    return str(sysn), str(proc), idx


def good():
    d = {"lo": ("0x9", "unknown")}
    d.update({n: (f, "down") for n, f in DOWN.items()})
    return d


def run(tmp, **kw):
    devs = kw.pop("devs", good())
    s, p, i = build(tmp, devs, **kw)
    return network_isolated(s, p, i)


def test_docker_none_ok(tmp_path):
    assert run(tmp_path)


def test_up_adapter_rejected(tmp_path):
    d = good()
    d["eth0"] = ("0x1003", "up")
    assert not run(tmp_path, devs=d)


def test_operstate_not_down_rejected(tmp_path):
    d = good()
    d["sit0"] = ("0x80", "unknown")
    assert not run(tmp_path, devs=d)


def test_name_spoof_rejected(tmp_path):
    d = good()
    d["lo"] = ("0x1003", "up")  # named lo but not loopback
    assert not run(tmp_path, devs=d)


def test_ipv4_route_rejected(tmp_path):
    assert not run(tmp_path, route="sit0\t00000000\t00000000\t0001\n")


def test_ipv6_route_other_dev_rejected(tmp_path):
    assert not run(tmp_path, v6r="0" * 32 + " 00 x x x x x x x gre0\n")


def test_ipv6_addr_other_dev_rejected(tmp_path):
    assert not run(tmp_path, inet6="fe80" + "0" * 28 + " 02 40 20 80 sit0\n")


def test_index_mismatch_rejected(tmp_path):
    s, p, _ = build(tmp_path, good())
    assert not network_isolated(s, p, lambda: [(1, "lo")])


def test_uninspectable_rejected(tmp_path):
    s, p, i = build(tmp_path, good())
    os.remove(os.path.join(p, "if_inet6"))
    assert not network_isolated(s, p, i)
    assert not network_isolated(str(tmp_path / "nope"), p, i)
