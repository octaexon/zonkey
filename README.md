# zonkey

A small, readable Python platform for autonomous RC cars: a camera, a gamepad,
a neural-network pilot and a Raspberry Pi.

A car is a YAML file listing its parts and how they connect. zonkey checks the
wiring before anything moves, runs the parts in a fixed-rate loop, and always
leaves the motor at neutral when it stops, whatever the reason.

> **Status:** early development. The design is in [docs/design.md](docs/design.md);
> progress follows its milestones (§17). Only the project skeleton (M0) exists so far.

## Development (macOS or Linux)

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync                 # create .venv with zonkey and the dev tools
uv run zonkey --help
uv run pytest
uv run ruff check && uv run ruff format --check
uv run pyright
```

With Nix, `nix develop` (or [direnv](https://direnv.net/) with `direnv allow`,
once) gives you uv, Python 3.13 and the dev tools without installing them, and
syncs `.venv` on entry. Commands then work without `uv run`.

Everything except the real hardware drivers runs on a laptop, using fake hardware.

## On the car

The target board is a Raspberry Pi 3 Model B running 64-bit Raspberry Pi OS Lite.
`picamera2` is installed with apt, so the Python environment has to see the
system packages:

```sh
sudo apt install -y python3-picamera2 --no-install-recommends
uv venv --system-site-packages
uv sync --extra pi
```

See [docs/design.md](docs/design.md) §15 for the full setup notes.

## History

zonkey is a ground-up rewrite of
[muleAI](https://github.com/bmj-autonomous/muleAI) (2018–2019), written by
octaexon and Marcus Jones, which was itself inspired by
[DonkeyCar](https://github.com/autorope/donkeycar). zonkey reuses ideas from
both projects, not their code.

## Licence

[MIT](LICENSE)
