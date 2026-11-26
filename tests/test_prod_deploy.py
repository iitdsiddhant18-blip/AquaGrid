"""Verification tests for Oracle Cloud + Caddy production deployment configuration."""

from __future__ import annotations

import yaml

from src.config import PROJECT_ROOT


def _compose_loader() -> type[yaml.SafeLoader]:
    """YAML SafeLoader supporting Docker Compose's !reset merge tag."""

    class _ComposeSafeLoader(yaml.SafeLoader):
        pass

    _ComposeSafeLoader.add_constructor(
        "!reset", lambda loader, node: loader.construct_sequence(node)
    )
    return _ComposeSafeLoader


def test_caddyfile_routes_all_three_microservices_under_api_domain() -> None:
    caddy_path = PROJECT_ROOT / "Caddyfile"
    assert caddy_path.is_file(), f"Missing Caddyfile at {caddy_path}"
    text = caddy_path.read_text(encoding="utf-8")

    assert "{$API_DOMAIN}" in text
    assert "handle_path /svc/ingestion/*" in text
    assert "reverse_proxy ingestion:8001" in text
    assert "handle_path /svc/detection/*" in text
    assert "reverse_proxy detection:8002" in text
    assert "handle_path /svc/alerting/*" in text
    assert "reverse_proxy alerting:8003" in text


def test_prod_compose_hides_internal_ports_and_exposes_only_caddy_80_443() -> None:
    prod_path = PROJECT_ROOT / "docker-compose.prod.yml"
    assert prod_path.is_file(), f"Missing docker-compose.prod.yml at {prod_path}"
    raw = prod_path.read_text(encoding="utf-8")
    assert "L-TOWN_Real" not in raw

    cfg = yaml.load(raw, Loader=_compose_loader())
    services = cfg["services"]
    assert set(services.keys()) == {
        "postgres",
        "rabbitmq",
        "ingestion",
        "detection",
        "alerting",
        "caddy",
    }

    for internal_svc in ["postgres", "rabbitmq", "ingestion", "detection", "alerting"]:
        assert services[internal_svc]["ports"] == []
        assert services[internal_svc]["restart"] == "unless-stopped"

    caddy = services["caddy"]
    assert caddy["ports"] == ["80:80", "443:443"]
    assert "./Caddyfile:/etc/caddy/Caddyfile:ro" in caddy["volumes"]


def test_dockerfile_includes_arm64_build_tools_and_env_example_declares_api_domain() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "build-essential" in dockerfile
    assert "cmake" in dockerfile

    env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "API_DOMAIN=" in env_example
