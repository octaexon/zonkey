# zonkey

A small, readable Python platform for autonomous RC cars: a camera, a gamepad,
a neural-network pilot and a Raspberry Pi.

A car is a YAML file listing its parts and how they connect. zonkey checks the
wiring before anything moves, runs the parts in a fixed-rate loop, and always
leaves the motor at neutral when it stops, whatever the reason.

> **Status:** early development. The design is in [docs/design.md](docs/design.md);
> progress follows its milestones (§17). Done: the core (M1). Written and tested
> on fake hardware, not yet on the car: manual driving with a PS3 controller, Pi
> camera and PCA9685 (M2).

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

Everything except the real hardware drivers runs on a laptop, using fake hardware:

```sh
uv run zonkey check cars/example.yml
uv run zonkey drive cars/example.yml --fake-hardware --max-ticks 100
```

## On the car

The target board is a Raspberry Pi 3 Model B running 64-bit Raspberry Pi OS Lite
(Trixie). `picamera2` is installed with apt, so the environment must use the
system Python and see its packages:

```sh
sudo apt install -y python3-picamera2 --no-install-recommends
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --extra pi
python -c "import picamera2"   # in .venv; checks the camera library loads
```

On Bookworm, apt's camera libraries are built for numpy 1.x while zonkey
installs numpy 2.x, which may stop `picamera2` from loading; Trixie avoids this.

Then, on the car:

```sh
uv run zonkey gamepad                    # check the PS3 controller is paired and mapped
uv run zonkey calibrate cars/example.yml # find the servo and ESC pulses (wheels off the ground)
uv run zonkey drive cars/example.yml     # drive; Cross is the emergency stop, Start clears it
```

[docs/pi-setup.md](docs/pi-setup.md) covers the whole setup, from a blank SD card
to wiring, pairing the controller and testing the car.

## History

zonkey is a ground-up rewrite of
[muleAI](https://github.com/bmj-autonomous/muleAI) (2018–2019), written by
octaexon and Marcus Jones, which was itself inspired by
[DonkeyCar](https://github.com/autorope/donkeycar). zonkey reuses ideas from
both projects, not their code.

## Licence

[MIT](LICENSE)
