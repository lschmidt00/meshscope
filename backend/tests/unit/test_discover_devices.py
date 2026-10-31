from __future__ import annotations

import ipaddress

import pytest

from fmo.application.use_cases.discover_devices import (
    DiscoverDevices,
    DiscoveryOptions,
    PortProbeMode,
)
from fmo.domain.models import DeviceType, DiscoverySource, MacAddress, NetworkInterface
from tests.fakes import (
    BOX_IP,
    LAN,
    REPEATER_IP,
    TV_IP,
    FakeDescriptions,
    FakeInterfaces,
    FakeMacLookup,
    FakeProber,
    FakeResolver,
    FakeSsdp,
    fixture_description,
    ssdp_response,
)

pytestmark = pytest.mark.anyio

BOX_DESC = fixture_description("tr64desc_fritzbox_7590ax.xml")
REPEATER_DESC = fixture_description("tr64desc_repeater_6000.xml")
TV_DESC = fixture_description("tr64desc_foreign.xml")


def make_use_case(
    *,
    interfaces: FakeInterfaces | None = None,
    ssdp: FakeSsdp | None = None,
    resolver: FakeResolver | None = None,
    prober: FakeProber | None = None,
    descriptions: FakeDescriptions | None = None,
    mac_lookup: FakeMacLookup | None = None,
) -> DiscoverDevices:
    return DiscoverDevices(
        interfaces=interfaces or FakeInterfaces(),
        ssdp=ssdp or FakeSsdp(),
        resolver=resolver or FakeResolver(),
        prober=prober or FakeProber(),
        descriptions=descriptions
        or FakeDescriptions({BOX_IP: BOX_DESC, REPEATER_IP: REPEATER_DESC, TV_IP: TV_DESC}),
        mac_lookup=mac_lookup or FakeMacLookup(),
    )


async def test_finds_box_and_repeater_via_ssdp_and_dns() -> None:
    progress: list[tuple[float, str]] = []
    use_case = make_use_case(
        ssdp=FakeSsdp(
            [
                ssdp_response(BOX_IP),
                ssdp_response(REPEATER_IP),
                ssdp_response(TV_IP, server="Linux UPnP/1.0 SmartTV"),
            ]
        ),
        resolver=FakeResolver({"fritz.box": [BOX_IP]}),
    )
    report = await use_case.execute(progress=lambda f, m: progress.append((f, m)))

    assert [d.model for d in report.devices] == ["FRITZ!Box 7590 AX", "FRITZ!Repeater 6000"]
    box, repeater = report.devices
    assert box.ip_address == BOX_IP
    assert box.mac == MacAddress.parse("3C:A6:2F:01:02:AB")
    assert box.firmware_version == "7.57"
    assert box.device_type is DeviceType.ROUTER
    assert box.sources == {DiscoverySource.SSDP, DiscoverySource.DNS, DiscoverySource.DESCRIPTION}
    assert repeater.device_type is DeviceType.REPEATER
    assert report.interfaces == (LAN,)
    assert report.warnings == ()
    assert progress[-1][0] == 1.0
    assert [p[0] for p in progress] == sorted(p[0] for p in progress)


async def test_foreign_devices_are_discarded() -> None:
    use_case = make_use_case(ssdp=FakeSsdp([ssdp_response(TV_IP)]))
    report = await use_case.execute(DiscoveryOptions(port_probe=PortProbeMode.NEVER))
    assert report.devices == ()


async def test_port_probe_runs_automatically_when_nothing_found() -> None:
    prober = FakeProber(open_hosts={BOX_IP})
    use_case = make_use_case(prober=prober)
    report = await use_case.execute()
    assert len(prober.probed) == 253  # /24 ohne Netz-, Broadcast- und eigene Adresse
    assert LAN.address not in prober.probed
    assert [d.ip_address for d in report.devices] == [BOX_IP]
    assert DiscoverySource.PORT_PROBE in report.devices[0].sources


async def test_port_probe_skipped_when_ssdp_found_something() -> None:
    prober = FakeProber(open_hosts={BOX_IP})
    use_case = make_use_case(ssdp=FakeSsdp([ssdp_response(REPEATER_IP)]), prober=prober)
    await use_case.execute()
    assert prober.probed == []


async def test_port_probe_always() -> None:
    prober = FakeProber(open_hosts={BOX_IP})
    use_case = make_use_case(ssdp=FakeSsdp([ssdp_response(REPEATER_IP)]), prober=prober)
    report = await use_case.execute(DiscoveryOptions(port_probe=PortProbeMode.ALWAYS))
    assert {d.ip_address for d in report.devices} == {BOX_IP, REPEATER_IP}


async def test_large_subnet_is_not_probed() -> None:
    big = NetworkInterface(
        name="Firma",
        address=ipaddress.IPv4Address("10.0.0.10"),
        network=ipaddress.IPv4Network("10.0.0.0/16"),
    )
    prober = FakeProber()
    use_case = make_use_case(interfaces=FakeInterfaces([big]), prober=prober)
    report = await use_case.execute()
    assert prober.probed == []
    assert any("zu groß" in w for w in report.warnings)


async def test_failures_become_warnings() -> None:
    use_case = make_use_case(
        ssdp=FakeSsdp(error=OSError("multicast blockiert")),
        prober=FakeProber(error=OSError("zu viele Sockets")),
    )
    report = await use_case.execute()
    assert report.devices == ()
    assert any("SSDP" in w for w in report.warnings)
    assert any("Port-Scan" in w for w in report.warnings)


async def test_no_interfaces_still_tries_dns() -> None:
    ssdp = FakeSsdp()
    use_case = make_use_case(
        interfaces=FakeInterfaces([]),
        ssdp=ssdp,
        resolver=FakeResolver({"fritz.box": [BOX_IP]}),
    )
    report = await use_case.execute()
    assert ssdp.calls == 0
    assert [d.ip_address for d in report.devices] == [BOX_IP]
    assert any("Netzwerkschnittstelle" in w for w in report.warnings)


async def test_dns_loopback_and_public_addresses_are_ignored() -> None:
    use_case = make_use_case(
        resolver=FakeResolver(
            {"fritz.box": [ipaddress.IPv4Address("127.0.0.1"), ipaddress.IPv4Address("8.8.8.8")]}
        )
    )
    report = await use_case.execute(DiscoveryOptions(port_probe=PortProbeMode.NEVER))
    assert report.devices == ()


async def test_mac_from_arp_cache_when_udn_has_none() -> None:
    from dataclasses import replace

    description = replace(REPEATER_DESC, udn="uuid:ohne-mac")
    mac = MacAddress.parse("DC:39:6F:0A:0B:0C")
    use_case = make_use_case(
        ssdp=FakeSsdp([ssdp_response(REPEATER_IP)]),
        descriptions=FakeDescriptions({REPEATER_IP: description}),
        mac_lookup=FakeMacLookup({REPEATER_IP: mac}),
    )
    report = await use_case.execute()
    assert report.devices[0].mac == mac
    assert DiscoverySource.ARP_CACHE in report.devices[0].sources


async def test_same_device_on_two_addresses_is_merged() -> None:
    second_ip = ipaddress.IPv4Address("192.168.178.2")
    use_case = make_use_case(
        ssdp=FakeSsdp([ssdp_response(BOX_IP), ssdp_response(second_ip)]),
        descriptions=FakeDescriptions({BOX_IP: BOX_DESC, second_ip: BOX_DESC}),
    )
    report = await use_case.execute()
    assert len(report.devices) == 1
