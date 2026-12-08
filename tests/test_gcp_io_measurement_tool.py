import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml


_path = Path(__file__).parent.parent / "tools" / "io_properties_measurements" / "get_scylla_io_properties_gcp.py"
_spec = importlib.util.spec_from_file_location("get_scylla_io_properties_gcp", _path)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

MEASURED = {"read_iops": 1, "read_bandwidth": 2, "write_iops": 3, "write_bandwidth": 4}
IOTUNE = {**MEASURED, "iotune_ran": True, "bundled_local_ssds": 1}

GCP_IO_PARAMS = """\
z3-highmem-8-highlssd:
  read_iops: 750000
  read_bandwidth: 3221225472
  write_iops: 500000
  write_bandwidth: 2684354560

# Local SSD (NVMe) performance limits published by Google
local_ssd_nvme:
  1:
    read_iops: 170000
    read_bandwidth: 692060160
    write_iops: 90000
    write_bandwidth: 367001600
"""


def test_update_gcp_params_adds_and_replaces_flat_entries(tmp_path):
    params = tmp_path / "gcp_io_params.yaml"
    params.write_text(GCP_IO_PARAMS)

    tool.update_gcp_params(
        [
            {"machine_type": "c4-highmem-8-lssd", **IOTUNE},
            {"machine_type": "z3-highmem-8-highlssd", **IOTUNE},
            # no "lssd" in the name, but GCE bundles local SSD with it
            {"machine_type": "z4m-highmem-16", **IOTUNE},
            {"machine_type": "c4d-highmem-8-lssd", "error": "boom"},
            # numbers that came from a preset, or iotune unknown, are not measurements
            {"machine_type": "c4d-highmem-16-lssd", **MEASURED, "iotune_ran": False, "bundled_local_ssds": 1},
            {"machine_type": "c4d-highmem-32-lssd", **MEASURED, "iotune_ran": None, "bundled_local_ssds": 1},
            # keyed by disk count, a flat entry would override measured_local_ssd / local_ssd_nvme
            {"machine_type": "n2-highmem-32", **IOTUNE, "bundled_local_ssds": 0},
        ],
        path=params,
    )

    text = params.read_text()
    after = yaml.safe_load(text)
    assert after["c4-highmem-8-lssd"] == MEASURED
    assert after["z3-highmem-8-highlssd"] == MEASURED
    assert after["z4m-highmem-16"] == MEASURED
    assert not {"c4d-highmem-8-lssd", "c4d-highmem-16-lssd", "c4d-highmem-32-lssd", "n2-highmem-32"} & after.keys()
    assert after["local_ssd_nvme"] == yaml.safe_load(GCP_IO_PARAMS)["local_ssd_nvme"]
    # new flat entries go above Google's table and keep its comment
    assert text.index("c4-highmem-8-lssd:") < text.index("# Local SSD (NVMe) performance limits")


def test_update_gcp_params_without_the_marker_fails(tmp_path):
    params = tmp_path / "gcp_io_params.yaml"
    params.write_text("z3-highmem-8-highlssd:\n  read_iops: 1\n")
    with pytest.raises(ValueError, match="Local SSD"):
        tool.update_gcp_params([{"machine_type": "c4-highmem-8-lssd", **IOTUNE}], path=params)


def test_delete_vm_reports_a_failed_delete(monkeypatch):
    def run(cmd, **_):
        return subprocess.CompletedProcess(cmd, returncode=1, stdout="", stderr="permission denied\n")

    monkeypatch.setattr(tool.subprocess, "run", run)
    assert tool.delete_vm("vm", "us-east1-b") == "permission denied"

    monkeypatch.setattr(tool.subprocess, "run", lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, "", ""))
    assert tool.delete_vm("vm", "us-east1-b") is None

    # the VM was never created, nothing to delete
    not_found = "ERROR: (gcloud.compute.instances.delete) The resource 'vm' was not found"
    monkeypatch.setattr(tool.subprocess, "run", lambda cmd, **_: subprocess.CompletedProcess(cmd, 1, "", not_found))
    assert tool.delete_vm("vm", "us-east1-b") is None


def test_arm_machine_types_boot_from_the_arm_image():
    args = SimpleNamespace(image="x86-image", arm_image="arm-image")
    assert tool.image_for("c4-highmem-8-lssd", args) == "x86-image"
    assert tool.image_for("c4d-highmem-8-lssd", args) == "x86-image"
    assert tool.image_for("c4a-highmem-8-lssd", args) == "arm-image"
    assert tool.image_for("t2a-standard-4", args) == "arm-image"
    with pytest.raises(ValueError, match="--arm-image"):
        tool.image_for("c4a-highmem-8-lssd", SimpleNamespace(image="x86-image", arm_image=None))


def test_create_vm_retries_with_the_maintenance_policy_gce_takes(monkeypatch, tmp_path):
    (tmp_path / "key.pub").write_text("ssh-ed25519 AAAA")
    args = SimpleNamespace(
        image="image", arm_image=None, key_path=str(tmp_path / "key"), network="default", username="u"
    )
    rejected = (
        "ERROR: (gcloud.compute.instances.create) Could not fetch resource:\n - Invalid value for field "
        "'resource.scheduling.onHostMaintenance': 'TERMINATE'. Scheduling must have onHostMaintenance be one of "
        "the following valid types: [MIGRATE]. But was TERMINATE"
    )
    policies = []

    def gcloud(*cmd):
        policies.append(next(a for a in cmd if a.startswith("--maintenance-policy=")))
        if policies[-1] == "--maintenance-policy=TERMINATE":
            raise subprocess.CalledProcessError(1, cmd, stderr=rejected)
        return '[{"networkInterfaces": [{"accessConfigs": [{"natIP": "1.2.3.4"}]}]}]'

    monkeypatch.setattr(tool, "gcloud", gcloud)
    assert tool.create_vm("vm", "z4d-highmem-8-highlssd", "us-central1-a", args) == "1.2.3.4"
    assert policies == ["--maintenance-policy=TERMINATE", "--maintenance-policy=MIGRATE"]


def test_bundled_local_ssds(monkeypatch):
    answers = {
        "z4d-highmem-16-highlssd": '{"name": "z4d-highmem-16-highlssd", "bundledLocalSsds": {"partitionCount": 2}}',
        "n2-highmem-8": '{"name": "n2-highmem-8"}',
    }
    monkeypatch.setattr(tool, "gcloud", lambda *cmd: answers[cmd[3]])
    assert tool.bundled_local_ssds("z4d-highmem-16-highlssd", "us-east4-a") == 2
    assert tool.bundled_local_ssds("n2-highmem-8", "us-east4-a") == 0
