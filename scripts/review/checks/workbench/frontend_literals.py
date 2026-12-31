"""Backend-owned workbench literals and labels the frontend must fetch from the API."""

from collections.abc import Iterable

from scripts.config.models import api as model_cfg
from scripts.launchers.workbench import api as workbench_api


def _add_values(owners: dict[str, str], values: Iterable[str], label: str) -> None:
    for value in values:
        owners[value] = label


def _add_fields(owners: dict[str, str], mapping: dict[str, object], fields: tuple[str, ...], label: str) -> None:
    for field in fields:
        value = mapping.get(field)
        if isinstance(value, str) and value:
            owners[value] = label


def _metadata_rows(metadata: dict[str, object], key: str) -> list[dict[str, object]]:
    value = metadata.get(key)
    if isinstance(value, dict):
        return [value]
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _metadata_literals(metadata: dict[str, object]) -> dict[str, str]:
    owners: dict[str, str] = {}
    for key in ("stages", "coding", "multilingual", "listeners"):
        for row in _metadata_rows(metadata, key):
            _add_fields(owners, row, ("model", "framework", "service_id"), "workbench /api/ui metadata")
            models = row.get("models")
            if isinstance(models, list):
                for model in models:
                    if isinstance(model, dict):
                        _add_fields(owners, model, ("id", "label"), "workbench /api/ui metadata")
    routes = metadata.get("routes")
    if isinstance(routes, dict):
        _add_values(owners, (value for value in routes.values() if isinstance(value, str)), "workbench routes")
    return owners


def backend_owned_labels() -> dict[str, str]:
    """Display labels owned by model categories and backend metadata rows."""
    labels = dict.fromkeys(model_cfg.CATEGORY_LABELS.values(), "model category labels")
    metadata = workbench_api.ui_metadata()
    for key in ("stages", "coding", "multilingual", "listeners"):
        for row in _metadata_rows(metadata, key):
            title = row.get("title")
            if isinstance(title, str) and title:
                labels[title] = "workbench /api/ui metadata"
    return labels


def backend_owned_literals(stage_combinations: Iterable[str]) -> dict[str, str]:
    """Backend-owned data values the workbench UI must fetch over the API instead of copying."""
    owners: dict[str, str] = {}
    _add_values(owners, stage_combinations, "stages.COMBINATIONS")
    owners.update(_metadata_literals(workbench_api.ui_metadata()))
    for commands in workbench_api.VIEW_COMMANDS.values():
        _add_values(owners, commands, "workbench view commands")
    _add_values(owners, workbench_api.SERVICE_BATS.values(), "workbench service commands")
    for service_id in workbench_api.SERVICE_ENDPOINTS:
        _add_values(owners, (service_id,), f"service endpoint {service_id}")
    for link in workbench_api.GATEWAY_LINKS.values():
        _add_values(owners, (link["label"], link["href"]), "workbench gateway links")
    _add_values(owners, (model.label for model in model_cfg.MODELS), "model catalog")
    _add_values(owners, (model.label.split("/", 1)[-1] for model in model_cfg.MODELS), "model catalog short name")
    return owners
