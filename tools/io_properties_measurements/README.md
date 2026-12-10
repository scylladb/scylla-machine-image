# Scylla IO Properties Retriever

This Python script launches AWS EC2 instances with a specified AMI and instance type(s), waits for them to boot up, connects via SSH, and retrieves the contents of `/etc/scylla.d/io_properties.yaml` if available (waiting up to 30 minutes for the file to appear).

## Features

- **Single Instance Processing**: Launch and process individual instance types
- **Family Processing**: Automatically detect and process all instance types in a family (e.g., `i8g` → `i8g.large`, `i8g.xlarge`, etc.)
- **Parallel Processing**: Process multiple instances concurrently to speed up data collection
- **Cost Estimation**: Preview estimated AWS costs before launching instances
- **Configuration Files**: Save and load settings from YAML configuration files
- **Progress Indicators**: Real-time progress tracking for long-running operations
- **Human-Readable Output**: Always displays IO properties in easy-to-read table format
- **Dry Run Mode**: Preview operations without launching actual instances
- **Error Recovery**: Robust error handling and retry mechanisms

## Prerequisites

- AWS credentials configured (e.g., via AWS CLI or environment variables)
- An SSH key pair created in AWS EC2
- The private key file saved locally
- A security group that allows SSH (port 22) inbound traffic from your IP address or 0.0.0.0/0 (default: 'sg-088128b2712c264d1')

## Installation

### Using uv 
From the root of the scylla-machine-image repository:

```bash
# Install all dependencies including io-properties tools
uv sync --extra io-properties

# Or install as part of dev dependencies
uv sync --extra dev
```


## Usage

```
python get_scylla_io_properties.py --ami <AMI_ID> --instance-type <INSTANCE_TYPE> --key-path <PATH_TO_PRIVATE_KEY>
```

### Arguments

- `--ami`: The AMI ID to use for the instance
- `--instance-type`: Instance type (e.g., i8g.2xlarge) or family (e.g., i8g for all i8g instances) - hyphens will be converted to dots automatically
- `--key-path`: Path to your private SSH key file (required)
- `--key-name`: Name of the key pair in AWS (optional, defaults to basename of key file without extension)
- `--security-group`: Security group name or ID (default: 'sg-088128b2712c264d1')
- `--subnet-id`: Subnet ID (optional, auto-detected from security group VPC if not specified)
- `--username`: SSH username (default: scyllaadm)
- `--region`: AWS region to use (default: us-east-1)
- `--parallel`: Number of instances to process in parallel (default: 1)
- `--dry-run`: Show what would be done without launching instances (useful for families)
- `--max-instances`: Maximum number of instances to process for a family (default: no limit)
- `--override`: Force re-running scylla_io_setup by removing existing io_properties.yaml file
- `--update-aws-params`: Update aws_io_params.yaml with collected IO properties
- `--aws-params-file`: Path to aws_io_params.yaml file (default: ../../common/aws_io_params.yaml)
- `--config`: Configuration file to load/save settings (default: config.yaml)
- `--save-config`: Save current settings to config file

## Configuration Files

You can save your settings to a configuration file for reuse:

```bash
# Save current settings
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g --key-path ~/.ssh/my-key.pem --save-config

# Use saved configuration
python get_scylla_io_properties.py --instance-type i8g.2xlarge
```

See `config.yaml` for an example configuration file.

## Examples

### Single Instance Type
```bash
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g.2xlarge --key-path ~/.ssh/my-key.pem
```

### Instance Family (All Types)
```bash
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g --key-path ~/.ssh/my-key.pem
```

### Parallel Processing
```bash
# Process up to 3 instances concurrently
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g --key-path ~/.ssh/my-key.pem --parallel 3
```

### Force IO Properties Regeneration
```bash
# Use --override to force re-running scylla_io_setup and generate fresh IO properties
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g.2xlarge --key-path ~/.ssh/my-key.pem --override
```

### Update AWS Parameters File
```bash
# Collect IO properties and update aws_io_params.yaml
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g --key-path ~/.ssh/my-key.pem --update-aws-params
```

Entries in aws_io_params.yaml are whole-instance values: they describe the RAID0
array of all local disks, the same as the io_properties.yaml read from the instance,
so the script writes them unchanged and `scylla_cloud_io_setup` copies them without
change. GCP, Azure and OCI presets use the same unit.

### Find new AWS sizes with no preset

AWS adds sizes to existing classes, and a size with no entry runs iotune on first
boot. This lists the sizes of every class in aws_io_params.yaml that have no entry:

```bash
aws ec2 describe-instance-types --region us-east-1 \
    --filters Name=instance-storage-supported,Values=true \
    --query 'InstanceTypes[].InstanceType' --output text \
| python3 -c "
import sys, yaml
presets = yaml.safe_load(open('common/aws_io_params.yaml'))
classes = {k.split('.')[0] for k in presets}
print('\n'.join(sorted(t for t in sys.stdin.read().split() if t.split('.')[0] in classes and t not in presets)) or 'none')"
```

Measure each size it lists with `--update-aws-params`, and add its local disks to
`AWS_LOCAL_DISKS` in `tests/test_aws_instance.py`.

After any change to a `*_io_params.yaml` (any cloud), regenerate the preset history so
running nodes get the new values on upgrade: see
[Adding or changing a preset](../../README.md#adding-or-changing-a-preset).

### Instance Family with Limits
```bash
python get_scylla_io_properties.py --ami ami-12345678 --instance-type i8g --key-path ~/.ssh/my-key.pem --max-instances 3 --dry-run
```

### Using Configuration File
```bash
# Load settings from config file
python get_scylla_io_properties.py --config my-config.yaml --instance-type i8g.large

# Save current command line settings to config
python get_scylla_io_properties.py --ami ami-12345678 --key-path ~/.ssh/my-key.pem --save-config
```

## Parallel Processing

For processing multiple instances (families), you can use parallel execution:

- `--parallel 1`: Sequential processing (default)
- `--parallel 3`: Process up to 3 instances concurrently
- Automatically handles dependencies and resource conflicts
- Shows progress indicators during parallel execution

**Note:** Parallel processing can significantly speed up data collection but may increase AWS API rate limits and temporary costs.

## Output Format

The script outputs IO properties in a human-readable table format:

```
IO Properties for i8g.2xlarge:
+-----------------------+-----------------+
| Property              | Value           |
+=======================+=================+
| disks.mountpoint      | /var/lib/scylla |
+-----------------------+-----------------+
| disks.read_iops       | 400000          |
+-----------------------+-----------------+
| disks.read_bandwidth  | 2000000000      |
+-----------------------+-----------------+
| disks.write_iops      | 271696          |
+-----------------------+-----------------+
| disks.write_bandwidth | 1314000000      |
+-----------------------+-----------------+
```

**Note**: YAML format is still used internally for saving IO properties to files (when using `--update-aws-params`), but the console output is always in table format for better readability.

## Override Flag

The `--override` flag provides a way to force fresh IO property measurements by:

1. **Removing existing IO properties**: Deletes `/etc/scylla.d/io_properties.yaml` if it exists
2. **Running scylla_io_setup**: Executes `scylla_io_setup` to perform actual disk benchmarking
3. **Generating new measurements**: Creates new IO properties based on real-time disk performance

This is useful when:
- You want fresh measurements instead of cached/pre-configured values
- The instance type is new and not in the pre-configured parameters
- You suspect the existing IO properties may be inaccurate
- You want to verify that measurements match expected performance

**Note**: Using `--override` will significantly increase processing time as it performs actual disk benchmarking on each instance.

## Notes

- Make sure your security group allows SSH (port 22) inbound traffic
- The instance will be terminated after retrieving the properties  
- If the file doesn't appear within the configured timeout, the script will fail
- When processing instance families, instances are launched and terminated sequentially by default
- Use `--dry-run` to preview which instance types would be processed without incurring charges
- The `--override` flag forces actual disk benchmarking which takes significantly longer than reading pre-configured values
- For large families, consider using `--max-instances` to limit processing
- Configuration files help maintain consistent settings across runs
- Progress indicators show real-time status for long-running operations

## GCP

`get_scylla_io_properties_gcp.py` measures GCP machine types with the gcloud CLI. It creates a VM from a Scylla image, reads `/etc/scylla.d/io_properties.yaml`, and deletes the VM. Every run is appended to `--results` (JSON lines). A successful run also has the raw `io_properties.yaml`, `lsblk` and the setup log. A failed run has `error` instead, and `delete_error` if the VM wasn't deleted.

Prerequisites: gcloud logged in, with the project set (`gcloud config set project ...`), an SSH key with its `.pub` next to it, and a network that allows SSH (`--network`, default `default`).

```bash
uv run --no-project --with pyyaml python tools/io_properties_measurements/get_scylla_io_properties_gcp.py \
    --image <image id> --key-path ~/.ssh/id_ed25519 \
    --zones us-east4-a,us-east4-b,us-east4-c --override --parallel 5 \
    --family '^z4d-' --update-gcp-params
```

- Use the newest `next` image. `--override` runs `scylla_io_setup` after the image setup. It also measures a family the image doesn't support yet, and a type that already has a preset.
- `--update-gcp-params` writes flat `<machine-type>:` entries (whole-instance values) to `common/gcp_io_params.yaml`, only for machine types with bundled local SSD and only when iotune ran.
- Zones are tried in order on a capacity or quota error. Families such as z4d have their own regional CPU and local SSD quotas (`CPUS_PER_VM_FAMILY`, `LOCAL_SSD_TOTAL_GB_PER_VM_FAMILY`), so keep `--parallel` within them, and run the largest sizes one at a time.
- `--dry-run` lists the machine types without creating VMs. `--keep` keeps the VMs.

## Presenting new presets in a PR

A PR that adds instance types with measured presets follows this layout, so a reviewer
can check every value against the vendor's spec. Examples:
[#1132](https://github.com/scylladb/scylla-machine-image/pull/1132) (Azure Lasv5/Laosv5),
[#1123](https://github.com/scylladb/scylla-machine-image/pull/1123) (AWS i9g/i9ge).

````markdown
Add <cloud> <families> (<CPU>, local NVMe) as supported instance families.

- `lib/scylla_cloud.py`: <families> are supported classes (<pattern notes, ENA, ...>).
- `common/<cloud>_net_params.json`: network parameters for all <N> sizes, from <source>.
- `common/<cloud>_io_params.yaml`: an io_properties preset for every size, whole-instance values for the RAID0 of all local disks.
- `common/<cloud>_io_params_history.yaml`: regenerated with `tools/gen_io_params_history.py`.
- `tests/test_<cloud>_instance.py`: <what the tests check>.

## Measurements

Measured with `tools/io_properties_measurements/<script> --override` (`scylla_io_setup`) on GA on-demand instances in <region>, using <image/AMI and its date>. <Runs per size: which sizes got repeat runs and why; "midpoint of 2 runs" / "per-metric median of 3 runs".>

Cells are **ours / <vendor> (deviation)**. <Vendor>'s figures are the <exact figure, e.g. "100% random read IOPS / Write IOPS", 4 KiB, aggregated over all volumes> of the [<spec page>](<url>). MB = 10^6 bytes. Cells 5% or more below <vendor> are in **bold**, cells 5% or more above it in green.

### <family>

| instance | disks | read IOPS | write IOPS | read MB/s | write MB/s |
|---|---|--:|--:|--:|--:|
| `i9g.12xlarge` | 2 x 5625 GB | **1,891,558 / 3,200,000 (-41%)** | $\color{green}{\textsf{2,360,594 / 2,200,000 (+7\\%)}}$ | 18,433 | 13,477 |

Notes:
- **<What matches>**: <which sizes are within how much>.
- **<What falls short>**: <sizes, metrics, by how much, repeat runs>. Tracked in [<JIRA-KEY>](<url>). The presets keep what iotune measures, like every other entry, so a node gets the same values it would get by running iotune at boot.

## Comparison with <other clouds>   <!-- optional -->

<Measured presets only, no performance claims.>

Fixes: <Jira URL>

Backport: the table and the history go together to release branches.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
````

Rules:
- **GA only**: use measurements from GA on-demand instances. Never preview or NDA numbers, ours or the vendor's.
- **Every size, every metric**: one table per family, one row per size (the row above is `i9g.12xlarge` from #1123).
- **Deviation**: `(ours - vendor) / vendor`, rounded to a whole percent, with a sign; zero is `0%`. Bold marks the problems: bold the whole cell (`**ours / vendor (-dev)**`) when ours is 5% or more below the vendor. A cell 5% or more above it is green, not bold: `$\color{green}{\textsf{ours / vendor (+dev\\%)}}$` (write `\\%`, a bare `%` starts a LaTeX comment). Never mark the instance name. The 5% applies to the rounded value, so a printed `(-5%)` is always bold.
- **Vendor figure**: link the official spec page and say exactly which figure is used (AWS: instance store "100% random read IOPS / Write IOPS", 4 KiB, aggregated; Azure: per-VM "max NVMe disk throughput"). Where the vendor publishes no figure for a column, show ours only and say so.
- **Repeat runs**: run a size again when its first run has a bold cell, to tell a real gap from noise. Say how many runs each size got and which value is kept.
- **Gaps**: a shortfall gets a Jira link. Presets still keep what iotune measured; don't "correct" them to the vendor figure.
- **No claims**: nothing beyond the vendor-vs-iotune comparison: no performance or benchmark claims, and no customer or fleet numbers.
