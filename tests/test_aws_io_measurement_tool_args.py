import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml


_path = Path(__file__).parent.parent / "tools" / "io_properties_measurements" / "get_scylla_io_properties.py"
_spec = importlib.util.spec_from_file_location("get_scylla_io_properties", _path)
tool = importlib.util.module_from_spec(_spec)
# The tool's AWS/SSH deps aren't in the "test" extra, and argument parsing doesn't use them.
with patch.dict(sys.modules, dict.fromkeys(("boto3", "botocore", "botocore.exceptions", "paramiko"), MagicMock())):
    _spec.loader.exec_module(tool)


def test_precedence_cli_over_config_over_defaults(tmp_path):
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(
        yaml.dump(
            {
                "region": "eu-west-1",
                "parallel": 2,
                "username": "cfguser",
                "max_instances": 4,
                "billing_project": "cfgproj",
            }
        )
    )

    args, _, _ = tool.parse_args(["--config", str(cfg), "--region", "us-west-2", "--parallel", "3", "--dry-run"])

    assert args.region == "us-west-2"  # command line beats config
    assert args.parallel == 3
    assert args.dry_run is True
    assert args.username == "cfguser"  # config beats default
    assert args.max_instances == 4
    assert args.billing_project == "cfgproj"
    assert args.aws_params_file == "../../common/aws_io_params.yaml"  # default
    assert args.config == str(cfg)


def test_defaults_without_config(tmp_path):
    args, _, _ = tool.parse_args(["--config", str(tmp_path / "missing.yaml")])

    assert (args.region, args.parallel, args.username, args.dry_run) == ("us-east-1", 1, "scyllaadm", False)


def test_update_aws_params_only_from_command_line(tmp_path):
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(yaml.dump({"update_aws_params": True}))

    args, _, _ = tool.parse_args(["--config", str(cfg)])
    assert args.update_aws_params is False  # never replayed from a config

    args, config, _ = tool.parse_args(["--config", str(tmp_path / "new.yaml"), "--update-aws-params"])
    assert args.update_aws_params is True
    assert "update_aws_params" not in config  # so --save-config never writes it
