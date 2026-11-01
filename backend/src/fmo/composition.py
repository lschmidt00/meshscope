"""Composition Root: verdrahtet Ports, Adapter und Use Cases.

Bewusst ohne DI-Framework. ``Adapters`` bündelt alle austauschbaren Infrastruktur-Teile;
Tests ersetzen sie durch Fakes, ohne dass Use Cases, Router oder CLI davon wissen.
Wird von der HTTP-API (``fmo.api``) und der Kommandozeile (``fmo.cli``) gemeinsam genutzt.
"""

from __future__ import annotations

from dataclasses import dataclass

from fmo import __version__
from fmo.application.jobs import JobRegistry
from fmo.application.monitoring import MonitoringService
from fmo.application.ports.clock import ClockPort
from fmo.application.ports.credentials import CredentialStorePort
from fmo.application.ports.discovery import (
    DescriptionPort,
    HostResolverPort,
    MacLookupPort,
    NetworkInterfacePort,
    PortProbePort,
    SsdpSearchPort,
    Tr064InspectorPort,
)
from fmo.application.ports.reporting import ReportFileStorePort, ReportRendererPort
from fmo.application.ports.repositories import UnitOfWorkPort
from fmo.application.ports.topology import MeshTopologyPort
from fmo.application.use_cases.discover_devices import DiscoverDevices, DiscoveryOptions
from fmo.application.use_cases.health import ComputeHealthScore, HealthQueries
from fmo.application.use_cases.monitoring import ApplyRetention, MeasurementQueries
from fmo.application.use_cases.networks import (
    InspectDevice,
    NetworkQueries,
    RefreshNetworkDevices,
    RegisterNetwork,
)
from fmo.application.use_cases.recommendations import (
    GenerateRecommendations,
    PlacementQueries,
    RecommendationQueries,
)
from fmo.application.use_cases.reports import GenerateReport, ReportQueries
from fmo.application.use_cases.topology import RefreshTopology, TopologyQueries
from fmo.core.config import Settings
from fmo.domain.monitoring.retention import RetentionPolicy
from fmo.domain.recommendations.engine import RecommendationEngine
from fmo.domain.scoring.scorer import HealthScorer
from fmo.infrastructure.clock import SystemClock
from fmo.infrastructure.discovery.arp_cache import SystemMacLookup
from fmo.infrastructure.discovery.description import HttpDescriptionFetcher
from fmo.infrastructure.discovery.dns import AsyncHostResolver
from fmo.infrastructure.discovery.interfaces import PsutilInterfaceEnumerator
from fmo.infrastructure.discovery.port_probe import AsyncTcpProber
from fmo.infrastructure.discovery.ssdp import AsyncSsdpSearcher
from fmo.infrastructure.fritz.inspector import FritzConnectionInspector
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.repositories import SqlUnitOfWork
from fmo.infrastructure.reporting.files import LocalReportFileStore
from fmo.infrastructure.reporting.pdf import ReportLabPdfRenderer
from fmo.infrastructure.security.credential_store import (
    InMemoryCredentialStore,
    KeyringCredentialStore,
)


@dataclass(slots=True)
class Adapters:
    interfaces: NetworkInterfacePort
    ssdp: SsdpSearchPort
    resolver: HostResolverPort
    prober: PortProbePort
    descriptions: DescriptionPort
    mac_lookup: MacLookupPort
    inspector: Tr064InspectorPort
    topology: MeshTopologyPort
    credentials: CredentialStorePort
    clock: ClockPort
    report_renderer: ReportRendererPort
    report_files: ReportFileStorePort

    @classmethod
    def production(cls, settings: Settings) -> Adapters:
        credentials: CredentialStorePort = (
            InMemoryCredentialStore()
            if settings.credential_store == "memory"
            else KeyringCredentialStore(settings.credential_service_name)
        )
        fritz = FritzConnectionInspector(
            timeout_s=settings.tr064_timeout_s, use_tls=settings.tr064_use_tls
        )
        return cls(
            interfaces=PsutilInterfaceEnumerator(),
            ssdp=AsyncSsdpSearcher(),
            resolver=AsyncHostResolver(),
            prober=AsyncTcpProber(),
            descriptions=HttpDescriptionFetcher(),
            mac_lookup=SystemMacLookup(),
            inspector=fritz,
            topology=fritz,
            credentials=credentials,
            clock=SystemClock(),
            report_renderer=ReportLabPdfRenderer(),
            report_files=LocalReportFileStore(settings.reports_dir),
        )


@dataclass(slots=True)
class Services:
    clock: ClockPort
    jobs: JobRegistry
    discover: DiscoverDevices
    discovery_options: DiscoveryOptions
    inspect: InspectDevice
    register_network: RegisterNetwork
    refresh_network: RefreshNetworkDevices
    networks: NetworkQueries
    refresh_topology: RefreshTopology
    topology: TopologyQueries
    compute_health: ComputeHealthScore
    health: HealthQueries
    generate_recommendations: GenerateRecommendations
    recommendations: RecommendationQueries
    placement: PlacementQueries
    measurements: MeasurementQueries
    retention: ApplyRetention
    monitoring: MonitoringService
    generate_report: GenerateReport
    reports: ReportQueries

    @classmethod
    def build(cls, settings: Settings, database: Database, adapters: Adapters) -> Services:
        def uow_factory() -> UnitOfWorkPort:
            return SqlUnitOfWork(database)

        inspect = InspectDevice(adapters.inspector, adapters.mac_lookup)
        refresh_topology = RefreshTopology(
            reader=adapters.topology,
            uow_factory=uow_factory,
            credentials=adapters.credentials,
            clock=adapters.clock,
        )
        scorer = HealthScorer()
        compute_health = ComputeHealthScore(
            uow_factory=uow_factory,
            clock=adapters.clock,
            scorer=scorer,
            refresh=refresh_topology,
        )
        generate_recommendations = GenerateRecommendations(
            compute_health=compute_health,
            uow_factory=uow_factory,
            clock=adapters.clock,
            engine=RecommendationEngine(scorer=scorer),
        )
        networks = NetworkQueries(
            uow_factory=uow_factory,
            credentials=adapters.credentials,
            report_files=adapters.report_files,
        )
        retention = ApplyRetention(
            uow_factory=uow_factory,
            clock=adapters.clock,
            policy=RetentionPolicy(
                raw_days=settings.retention_raw_days,
                hourly_days=settings.retention_hourly_days,
                snapshot_full_days=settings.retention_snapshot_full_days,
            ),
        )

        def analyze(network_id: int) -> float | None:
            run = generate_recommendations.execute(network_id, refresh_topology=True)
            return run.health.score.total

        monitoring = MonitoringService(
            list_networks=networks.list_networks,
            analyze=analyze,
            retention=retention,
            clock=adapters.clock,
            enabled=settings.monitoring_enabled,
            interval_minutes=settings.monitoring_interval_minutes,
            initial_delay_s=settings.monitoring_initial_delay_s,
        )
        return cls(
            clock=adapters.clock,
            jobs=JobRegistry(adapters.clock),
            discover=DiscoverDevices(
                interfaces=adapters.interfaces,
                ssdp=adapters.ssdp,
                resolver=adapters.resolver,
                prober=adapters.prober,
                descriptions=adapters.descriptions,
                mac_lookup=adapters.mac_lookup,
            ),
            discovery_options=discovery_options_from(settings),
            inspect=inspect,
            register_network=RegisterNetwork(
                inspect=inspect,
                uow_factory=uow_factory,
                credentials=adapters.credentials,
                clock=adapters.clock,
            ),
            refresh_network=RefreshNetworkDevices(
                inspect=inspect,
                uow_factory=uow_factory,
                credentials=adapters.credentials,
                clock=adapters.clock,
            ),
            networks=networks,
            refresh_topology=refresh_topology,
            topology=TopologyQueries(uow_factory=uow_factory),
            compute_health=compute_health,
            health=HealthQueries(uow_factory=uow_factory),
            generate_recommendations=generate_recommendations,
            recommendations=RecommendationQueries(uow_factory=uow_factory, clock=adapters.clock),
            placement=PlacementQueries(uow_factory=uow_factory),
            measurements=MeasurementQueries(uow_factory=uow_factory, clock=adapters.clock),
            retention=retention,
            monitoring=monitoring,
            generate_report=GenerateReport(
                uow_factory=uow_factory,
                clock=adapters.clock,
                compute_health=compute_health,
                renderer=adapters.report_renderer,
                files=adapters.report_files,
                app_version=__version__,
            ),
            reports=ReportQueries(
                uow_factory=uow_factory,
                files=adapters.report_files,
                media_type=adapters.report_renderer.media_type,
            ),
        )


def discovery_options_from(settings: Settings) -> DiscoveryOptions:
    return DiscoveryOptions(
        ssdp_timeout_s=settings.discovery_ssdp_timeout_s,
        description_timeout_s=settings.discovery_description_timeout_s,
        probe_timeout_s=settings.discovery_probe_timeout_s,
        max_probe_hosts=settings.discovery_max_probe_hosts,
    )
