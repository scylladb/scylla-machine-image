import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml


_TOOLS = Path(__file__).parent.parent / "tools" / "io_properties_measurements"
# The tools' cloud/SSH deps aren't in the "test" extra, and argument parsing doesn't use them.
_DEPS = {
    "oci": ("oci", "oci.core", "oci.core.models", "paramiko"),
    "azure": (
        "azure",
        "azure.core",
        "azure.core.exceptions",
        "azure.identity",
        "azure.mgmt",
        "azure.mgmt.compute",
        "azure.mgmt.network",
        "azure.mgmt.resource",
        "paramiko",
    ),
}


def _load(cloud):
    spec = importlib.util.spec_from_file_location(f"io_tool_{cloud}", _TOOLS / f"get_scylla_io_properties_{cloud}.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, dict.fromkeys(_DEPS[cloud], MagicMock())):
        spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("cloud", "write_flag", "write_key"),
    [("oci", "--update-oci-params", "update_oci_params"), ("azure", "--update-azure-params", "update_azure_params")],
)
def test_precedence_cli_over_config_over_defaults(tmp_path, cloud, write_flag, write_key):
    tool = _load(cloud)
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(yaml.dump({"parallel": 2, "username": "cfguser", "dry_run": True, write_key: True}))

    args, config, _ = tool.parse_args(["--config", str(cfg), "--parallel", "3"])

    assert args.parallel == 3  # command line beats config
    assert args.username == "cfguser"  # config beats default
    assert args.dry_run is True
    assert args.override is False  # default
    assert args.config == str(cfg)
    assert getattr(args, write_key) is False  # writing the params file is never replayed from a config

    args, config, _ = tool.parse_args(["--config", str(tmp_path / "new.yaml"), write_flag])
    assert getattr(args, write_key) is True
    assert write_key not in config  # so --save-config never writes it


def test_azure_resource_group_deleted_when_launch_fails_after_creating_it(tmp_path):
    tool = _load("azure")
    tool.ResourceManagementClient = MagicMock()
    tool.ComputeManagementClient = MagicMock()
    tool.ComputeManagementClient.return_value.virtual_machines.begin_create_or_update.side_effect = Exception(
        "AllocationFailed"
    )
    key = tmp_path / "id.pub"
    key.write_text("ssh-ed25519 AAAA")

    with (
        patch.object(tool, "delete_resource_group") as delete,
        patch.object(tool.uuid, "uuid4", return_value="abcd1234-x"),
    ):
        vm_size, result = tool.process_vm_parallel("Standard_L96aos_v5", "sub", "eastus", "img", str(key), "id", "u")

    assert result == {"error": "AllocationFailed"}
    tool.ResourceManagementClient.return_value.resource_groups.create_or_update.assert_called_once()
    delete.assert_called_once_with("sub", "io-test-rg-Standard-L96aos-v5-abcd1234")


def test_azure_resource_group_not_deleted_when_it_was_never_created():
    tool = _load("azure")
    tool.ResourceManagementClient = MagicMock()
    tool.ResourceManagementClient.return_value.resource_groups.create_or_update.side_effect = Exception(
        "OperationNotAllowed"
    )

    with patch.object(tool, "delete_resource_group") as delete:
        vm_size, result = tool.process_vm_parallel("Standard_L160iaos_v5", "sub", "eastus", "img", "key", "id", "u")

    assert result == {"error": "OperationNotAllowed"}
    delete.assert_not_called()
