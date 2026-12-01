"""Build offline reports from AMS bridge waveforms and elaborated Verilog."""
import argparse
from pathlib import Path


def wave_options(command, required):
    inputs = command.add_mutually_exclusive_group(required=required)
    inputs.add_argument("--result", type=Path, help="saved bridge run, read-results or waveforms JSON")
    inputs.add_argument("--job", help="existing bridge job or job directory")
    inputs.add_argument("--raw", type=Path, help="local VCD, ASCII PSF or Cadence VCSV")
    command.add_argument("--request", type=Path, help="bridge waveforms query for --job or --raw")
    command.add_argument("--signal", action="append", help="exact waveform name (repeatable)")
    command.add_argument("--source", help="exact source ID when a result has several sources")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ams-canvas", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    wave = commands.add_parser("wave", help="plot waveforms and inspect raw samples")
    wave_options(wave, required=True)
    wave.add_argument("-o", "--output", type=Path, required=True)

    arch = commands.add_parser("arch", help="draw a module schematic with optional waveform data")
    arch.add_argument("files", nargs="+", type=Path, help="Verilog/SystemVerilog source files")
    arch.add_argument("--top", required=True)
    arch.add_argument("-I", dest="includes", action="append", default=[], type=Path)
    arch.add_argument("-D", dest="defines", action="append", default=[])
    arch.add_argument("-G", dest="parameters", action="append", default=[], help="top parameter NAME=VALUE")
    wave_options(arch, required=False)
    arch.add_argument("--wave-root", default="", help="waveform instance path corresponding to the RTL top")
    arch.add_argument("-o", "--output", type=Path, required=True)

    job = commands.add_parser("job", help="combine a bridge job's frozen RTL and waveforms")
    job.add_argument("job", help="existing bridge job directory or job.json")
    job.add_argument("--view", type=Path, required=True, help="frozen RTL and probe mapping JSON")
    job.add_argument("--request", type=Path, help="optional bridge waveforms read query")
    job.add_argument("-o", "--output", type=Path, help="default: runs/canvas/<run-id>.html")

    args = parser.parse_args(argv)
    if args.request and not (args.job or args.raw):
        parser.error("--request requires --job or --raw")
    try:
        if args.command == "wave":
            from .wave_report import write_report
        elif args.command == "job":
            from .bridge_job import write_report
        else:
            from .rtl_report import write_report
        write_report(args)
    except ImportError as exc:
        parser.exit(2, f"ams-canvas: install ams-bridge[canvas] ({exc})\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"ams-canvas: {exc}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
